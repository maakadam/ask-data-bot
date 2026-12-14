"""Tests for the Reasoner: results, the analysis date, GuardedAgent and engine_fn.

Offline: no LLM or database calls. All data is made up.
"""

from decimal import Decimal

import pandas as pd
import pandasai as pai
import pytest
from pandasai.core.response import (
    ChartResponse,
    DataFrameResponse,
    ErrorResponse,
    NumberResponse,
    StringResponse,
)

from ask_data_bot.engine.guardrails import GuardrailError
from ask_data_bot.engine.reasoner import (
    MAX_RESULT_ROWS,
    MAX_TEXT_LENGTH,
    GuardedAgent,
    dated_question,
    make_engine,
    raw_result,
)

PAYMENTS = {"payments", "public.payments"}
PAYMENT_IDS = {"payment_id", "subscription_id"}
PAYMENT_COLUMNS = PAYMENT_IDS | {"payment_date", "amount_usd", "method"}


# --- Results ---


def test_raw_result_by_response_type():
    assert raw_result(NumberResponse(1234)) == 1234
    assert raw_result(StringResponse("Revenue was $1,234.")) == ("Revenue was $1,234.")
    table = pd.DataFrame({"device_type": ["iOS", "Web"], "signups": [12, 34]})
    result = raw_result(DataFrameResponse(table))
    assert result.to_dict("list") == {
        "device_type": ["iOS", "Web"],
        "signups": [12, 34],
    }


def test_raw_result_keeps_group_labels():
    payments = pd.DataFrame(
        {"method": ["card", "card", "paypal"], "amount_usd": [10.0, 12.0, 100.0]}
    )
    series = payments.groupby("method")["amount_usd"].sum()
    frame = payments.groupby("method").sum()

    for value in (series, frame):
        result = raw_result(DataFrameResponse(value))
        assert list(result.columns) == ["method", "amount_usd"]
        assert list(result["method"]) == ["card", "paypal"]


def test_raw_result_keeps_labels_from_an_unnamed_index():
    # Re-review R7: a sum over several columns has their names as its index.
    table = pd.DataFrame({"revenue": [1.0, 2.0], "refunds": [3.0, 4.0]})
    result = raw_result(DataFrameResponse(table[["revenue", "refunds"]].sum()))
    assert list(result.iloc[:, 0]) == ["revenue", "refunds"]


def test_raw_result_drops_row_numbers_after_a_sort():
    # Review F6: a sorted table has a plain index, not a group label.
    table = pd.DataFrame({"method": ["card", "paypal"], "revenue": [1.0, 2.0]})
    result = raw_result(DataFrameResponse(table.sort_values("revenue")))
    assert list(result.columns) == ["method", "revenue"]


def test_raw_result_returns_none_when_there_is_no_answer():
    long_table = pd.DataFrame({"n": range(MAX_RESULT_ROWS + 1)})
    assert raw_result(DataFrameResponse(long_table)) is None
    # Review F5: no rows (a period with no data).
    empty_table = pd.DataFrame({"method": [], "revenue": []})
    assert raw_result(DataFrameResponse(empty_table)) is None
    # Only empty cells: a SUM over a period with no rows gives NULL.
    null_table = pd.DataFrame({"revenue_usd": [None]})
    assert raw_result(DataFrameResponse(null_table)) is None
    # One row, one cell, but too long: glued rows, not an aggregate.
    wide_table = pd.DataFrame({"rows": ["x" * (MAX_TEXT_LENGTH + 1)]})
    assert raw_result(DataFrameResponse(wide_table)) is None
    long_text = "\n".join(f"line {n}" for n in range(MAX_RESULT_ROWS + 1))
    assert raw_result(StringResponse(long_text)) is None
    assert raw_result(StringResponse("x" * (MAX_TEXT_LENGTH + 1))) is None
    assert raw_result(NumberResponse(float("nan"))) is None
    assert raw_result(ErrorResponse()) is None
    assert raw_result(ChartResponse("exports/charts/chart.png", "")) is None


def test_dated_question_puts_the_date_first():
    text = dated_question("How much revenue last month?")
    assert "2026-09-24" in text and "August 2026" in text
    assert text.endswith("Question: How much revenue last month?")


# --- GuardedAgent on a local dataframe (DuckDB, no LLM, no database) ---


@pytest.fixture
def local_agent(tmp_path, monkeypatch):
    """A GuardedAgent on made-up payments; PandasAI's folders go to tmp_path."""
    monkeypatch.chdir(tmp_path)
    df = pai.DataFrame(
        pd.DataFrame(
            {
                "payment_id": [1, 2, 3],
                "amount_usd": [10.0, 12.0, 100.0],
                "method": ["card", "card", "paypal"],
            }
        )
    )
    name = df.schema.name
    agent = GuardedAgent(
        {
            "view": "public.payments",
            "df": df,
            "table_names": {name},
            "columns": {"payment_id", "amount_usd", "method"},
            "id_columns": {"payment_id"},
            "time_columns": set(),
        }
    )
    return agent, name


def test_guarded_agent_runs_and_records_an_allowed_query(local_agent):
    agent, name = local_agent
    sql = f"SELECT method, SUM(amount_usd) AS revenue FROM {name} GROUP BY method"

    result = agent._execute_sql_query(sql)

    assert dict(zip(result["method"], result["revenue"])) == {
        "card": 22.0,
        "paypal": 100.0,
    }
    assert agent.queries == [sql]


def test_guarded_agent_runs_checked_code(local_agent):
    agent, name = local_agent
    code = (
        f"df = execute_sql_query('SELECT SUM(amount_usd) AS total FROM {name}')\n"
        "result = {'type': 'number', 'value': float(df['total'].iloc[0])}"
    )

    result = agent.execute_code(code)

    assert result == {"type": "number", "value": 122.0}
    assert len(agent.queries) == 1
    assert agent.last_result.to_dict("list") == {"total": [122.0]}


def test_guarded_agent_blocks_code_before_it_runs(local_agent, tmp_path):
    agent, _ = local_agent
    marker = tmp_path / "ran.txt"
    code = f"import os\nopen({str(marker)!r}, 'w').write('ran')"

    with pytest.raises(GuardrailError, match="import os"):
        agent.execute_code(code)

    assert not marker.exists()


def test_guarded_agent_blocks_a_query_before_it_runs(local_agent):
    agent, name = local_agent

    with pytest.raises(GuardrailError):
        agent._execute_sql_query(f"SELECT payment_id, amount_usd FROM {name}")

    assert agent.queries == []


# --- engine_fn with a fake agent ---


class FakeDataFrame:
    """Records any query run on it directly, outside the agent."""

    def __init__(self):
        self.queries = []

    def execute_sql_query(self, sql):
        self.queries.append(sql)
        return pd.DataFrame()


class FakeAgent:
    """Returns a fixed response and records the question it got."""

    def __init__(self, response, queries, last_result=None):
        self.response = response
        self.planned_queries = queries
        self.planned_result = last_result
        self.queries = []
        self.last_result = None
        self.question = None

    def chat(self, question):
        self.question = question
        self.queries = list(self.planned_queries)
        self.last_result = self.planned_result
        return self.response


def make_fake_engine(
    response, queries=("SELECT SUM(amount_usd) FROM payments",), last_result=None
):
    """Return an engine_fn on one fake view, and the fake parts to inspect."""
    df = FakeDataFrame()
    dataset = {
        "view": "public.payments",
        "df": df,
        "table_names": PAYMENTS,
        "columns": PAYMENT_COLUMNS,
        "id_columns": PAYMENT_IDS,
        "time_columns": {"payment_date"},
    }
    agent = FakeAgent(response, queries, last_result)
    engine = make_engine({"public.payments": dataset}, agent_factory=lambda d: agent)
    return engine, df, agent


def test_engine_answers_with_result_and_query():
    engine, _, _ = make_fake_engine(NumberResponse(1234.0))

    outcome = engine(
        "How much revenue did we make last month?", ["public.payments"], []
    )

    assert outcome["ok"] is True
    assert outcome["label"] == "🔍"
    assert outcome["result"] == 1234.0  # raw: Output formats it
    assert outcome["query"] == "SELECT SUM(amount_usd) FROM payments"
    assert outcome["tables"] == ["public.payments"]
    # The analysis date is in the footer, not an assumption.
    assert outcome["assumptions"] == []


def test_engine_number_keeps_the_name_of_the_cell_it_came_from():
    cell = pd.DataFrame({"revenue_usd": [Decimal("97036.00")]})
    engine, _, _ = make_fake_engine(NumberResponse(97036.0), last_result=cell)

    outcome = engine("Total revenue in August 2026.", ["public.payments"], [])

    assert outcome["result"].to_dict("list") == {"revenue_usd": [97036.0]}


TWO_QUERIES = ("SELECT SUM(amount_usd) AS revenue FROM payments", "SELECT 2")


@pytest.mark.parametrize(
    "last_result, queries",
    [
        # No query result kept.
        (None, ("SELECT 1",)),
        # More than one cell.
        (pd.DataFrame({"method": ["card"], "revenue_usd": [97036.0]}), ("SELECT 1",)),
        # Worked out in Python: the cell isn't the number (review finding 1).
        (pd.DataFrame({"orders": [2147]}), ("SELECT 1",)),
        # Two queries: a ratio, say, named after the last one.
        (pd.DataFrame({"orders": [97036.0]}), TWO_QUERIES),
    ],
)
def test_engine_number_stays_bare_unless_one_cell_gave_it(last_result, queries):
    engine, _, _ = make_fake_engine(
        NumberResponse(97036.0), queries=queries, last_result=last_result
    )

    outcome = engine("Total revenue in August 2026.", ["public.payments"], [])

    assert outcome["result"] == 97036.0


def test_engine_returns_a_table_raw():
    table = pd.DataFrame({"method": ["card", "paypal"], "revenue_usd": [1.0, 2.0]})
    engine, _, _ = make_fake_engine(DataFrameResponse(table), last_result=table)

    outcome = engine("Revenue by method.", ["public.payments"], [])

    assert outcome["ok"] is True
    assert outcome["result"].equals(table)


def test_engine_gives_the_fixed_analysis_date_without_a_query():
    engine, df, agent = make_fake_engine(NumberResponse(1234.0))

    engine("How much revenue did we make last month?", ["public.payments"], [])

    assert "2026-09-24" in agent.question and "August 2026" in agent.question
    assert agent.question.endswith("How much revenue did we make last month?")
    assert df.queries == []  # no lookup, at startup or per question


def test_engine_returns_not_ok_when_pandasai_gives_up():
    engine, _, _ = make_fake_engine(ErrorResponse())

    outcome = engine(
        "How much revenue did we make last month?", ["public.payments"], []
    )

    assert outcome["ok"] is False
    assert outcome["result"] == ""


def test_engine_returns_not_ok_when_no_query_ran():
    # A number the generated code made up, or read from the prompt's sample rows.
    engine, _, _ = make_fake_engine(NumberResponse(1234), queries=())

    outcome = engine(
        "How much revenue did we make last month?", ["public.payments"], []
    )

    assert outcome["ok"] is False
    assert outcome["query"] == ""


@pytest.mark.parametrize("text", ["", "   \n"])
def test_engine_returns_not_ok_for_a_blank_result(text):
    engine, _, _ = make_fake_engine(StringResponse(text))

    outcome = engine("How many payments?", ["public.payments"], [])

    assert outcome["ok"] is False
    assert outcome["result"] == ""


@pytest.mark.parametrize(
    "response, queries",
    [
        # In the answer.
        (StringResponse("It is made-up-slack-secret"), ("SELECT 1 FROM payments",)),
        # In the query, through a SQL string.
        (
            NumberResponse(0),
            ("SELECT COUNT(*) FROM payments WHERE method = 'made-up-slack-secret'",),
        ),
    ],
)
def test_engine_never_posts_a_secret(monkeypatch, response, queries):
    monkeypatch.setenv("SLACK_BOT_TOKEN", "made-up-slack-secret")
    engine, _, _ = make_fake_engine(response, queries)

    outcome = engine("How many payments?", ["public.payments"], [])

    assert outcome["ok"] is False
    assert outcome["result"] == "" and outcome["query"] == ""


def test_engine_raises_for_a_view_outside_v1():
    engine, _, _ = make_fake_engine(NumberResponse(1))

    with pytest.raises(KeyError):
        engine("How many sessions?", ["public.sessions"], [])


@pytest.mark.parametrize("tables", [[], ["public.payments", "public.users"]])
def test_engine_raises_for_other_than_one_table(tables):
    # One table per question until backlog item 17; Triage refuses the rest.
    engine, _, agent = make_fake_engine(NumberResponse(1))

    with pytest.raises(ValueError):
        engine("How much revenue by country?", tables, [])
    assert agent.question is None


def test_engine_gets_the_rewritten_question_and_triage_assumptions():
    engine, _, agent = make_fake_engine(NumberResponse(1234.0))

    engine(
        "Total revenue in August 2026.",
        ["public.payments"],
        ["Revenue means payments, before refunds."],
    )

    assert "- Revenue means payments, before refunds." in agent.question
    assert agent.question.endswith("Question: Total revenue in August 2026.")


def test_engine_question_has_no_assumptions_line_without_assumptions():
    engine, _, agent = make_fake_engine(NumberResponse(1234.0))

    engine("Total revenue in August 2026.", ["public.payments"], [])

    assert "assumptions" not in agent.question
