"""Tests for the verified lane: the stored metrics, with a fake database.

Offline: no database calls. All numbers are made up.
"""

import datetime
import re

import pandas as pd
import pytest

from ask_data_bot.config import ANALYSIS_DATE, last_complete_month
from ask_data_bot.output.formatter import format_result
from ask_data_bot.verified.metrics import METRICS, make_metrics


def fake_db(table):
    """Return a fake ``run_query`` that answers with ``table`` and logs calls."""
    calls = []

    def run_query(table_name, sql):
        calls.append((table_name, sql))
        return table

    return run_query, calls


def test_the_three_metrics_of_the_spec():
    """Exactly the three metrics in docs/MVP.md, each on its table."""
    assert {name: metric["table"] for name, metric in METRICS.items()} == {
        "total_users": "public.users",
        "total_revenue": "public.payments",
        "revenue_last_month": "public.payments",
    }


@pytest.mark.parametrize("metric_id", sorted(METRICS))
def test_each_metric_runs_its_stored_query(metric_id):
    """The lane result is ✅, with the stored query and the metric's table."""
    run_query, calls = fake_db(pd.DataFrame({"value": [1234]}))

    result = make_metrics(run_query)(metric_id)

    metric = METRICS[metric_id]
    assert calls == [(metric["table"], metric["sql"])]
    assert result["ok"] is True
    assert result["label"] == "✅"
    assert result["query"] == metric["sql"]
    assert result["tables"] == [metric["table"]]
    assert result["assumptions"] == []
    assert result["result"].iat[0, 0] == 1234


@pytest.mark.parametrize("metric_id", sorted(METRICS))
def test_each_query_is_one_named_select(metric_id):
    """One SELECT on the metric's table, its one cell named with AS."""
    sql = METRICS[metric_id]["sql"]
    assert sql.startswith("SELECT ")
    assert ";" not in sql
    assert re.search(r"\bAS \w+\n", sql)
    assert f"FROM {METRICS[metric_id]['table']}" in sql


def test_the_number_keeps_its_name_in_the_reply():
    """Output shows the one cell as name: value, for example revenue_usd."""
    run_query, _ = fake_db(pd.DataFrame({"revenue_usd": [1234.0]}))
    result = make_metrics(run_query)("revenue_last_month")
    assert format_result(result["result"]) == "revenue_usd: 1,234"


@pytest.mark.parametrize(
    "table",
    [
        pd.DataFrame({"revenue_usd": [None]}),
        pd.DataFrame({"revenue_usd": [float("nan")]}),
        pd.DataFrame({"revenue_usd": []}),
        pd.DataFrame({"a": [1], "b": [2]}),
        pd.DataFrame({"a": [1, 2]}),
        pd.DataFrame({"a": ["text"]}),
    ],
)
def test_no_single_number_is_no_answer(table):
    """A NULL, an empty result or more than one cell is not ok."""
    run_query, _ = fake_db(table)
    result = make_metrics(run_query)("total_revenue")
    assert result["ok"] is False
    assert result["label"] == "✅"
    assert result["result"] == ""


@pytest.mark.parametrize("metric_id", sorted(METRICS))
def test_each_metric_has_a_fixed_reading(metric_id):
    """The reply's "I read this as:" line for a verified answer."""
    read_as = METRICS[metric_id]["read_as"]
    assert read_as.strip() and read_as.endswith(".")


def test_last_month_reading_names_the_last_complete_month():
    assert last_complete_month() in METRICS["revenue_last_month"]["read_as"]


def test_unknown_metric_raises():
    """An ID outside the list fails; the graph turns it into couldn't answer."""
    run_query, calls = fake_db(pd.DataFrame({"a": [1]}))
    with pytest.raises(KeyError):
        make_metrics(run_query)("revenue_by_method")
    assert calls == []


def test_fixed_dates_match_the_analysis_date():
    """The dates written into the queries follow ANALYSIS_DATE in config.py."""
    month_start = datetime.datetime.strptime(last_complete_month(), "%B %Y").date()
    month_end = ANALYSIS_DATE.replace(day=1)
    last_month = METRICS["revenue_last_month"]["sql"]
    assert f">= DATE '{month_start.isoformat()}'" in last_month
    assert f"< DATE '{month_end.isoformat()}'" in last_month
    day_after = ANALYSIS_DATE + datetime.timedelta(days=1)
    assert f"< DATE '{day_after.isoformat()}'" in METRICS["total_revenue"]["sql"]
