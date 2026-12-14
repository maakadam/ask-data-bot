"""Tests for the Reasoner: results, the analysis date, GuardedAgent and engine_fn.

Offline: no LLM or database calls. All data is made up.
"""

import math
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
from pandasai.exceptions import CodeExecutionError

from ask_data_bot.engine.guardrails import GuardrailError
from ask_data_bot.engine.reasoner import (
    GuardedAgent,
    dated_question,
    join_keys,
    join_lines,
    make_engine,
    raw_result,
)

PAYMENTS = {"payments", "public.payments"}
PAYMENT_IDS = {"payment_id", "subscription_id"}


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


def test_raw_result_returns_none_for_an_error_or_a_chart():
    assert raw_result(ErrorResponse()) is None
    assert raw_result(ChartResponse("exports/charts/chart.png", "")) is None


def test_raw_result_has_no_length_cap():
    # Output cuts a long table at 100 rows; the Engine passes it whole.
    long_table = pd.DataFrame({"day": range(250), "signups": range(250)})
    assert len(raw_result(DataFrameResponse(long_table))) == 250
    wide_table = pd.DataFrame({"rows": ["x" * 5000]})
    assert raw_result(DataFrameResponse(wide_table)).equals(wide_table)
    long_text = "\n".join(f"line {n}" for n in range(200))
    assert raw_result(StringResponse(long_text)) == long_text


def test_raw_result_keeps_an_empty_period():
    # Output replies "No data for that period." to these.
    empty_table = pd.DataFrame({"method": [], "revenue": []})
    assert raw_result(DataFrameResponse(empty_table)).empty
    # Only empty cells: a SUM over a period with no rows gives NULL.
    null_table = pd.DataFrame({"revenue_usd": [None]})
    assert raw_result(DataFrameResponse(null_table)).equals(null_table)
    assert math.isnan(raw_result(NumberResponse(float("nan"))))


def test_dated_question_puts_the_date_first():
    text = dated_question("How much revenue last month?")
    assert "2026-09-24" in text and "August 2026" in text
    assert text.endswith("Question: How much revenue last month?")


def test_dated_question_asks_for_no_chart():
    text = dated_question("Revenue by month.")
    assert "never a chart or plot" in text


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
        [
            {
                "view": "public.payments",
                "name": name,
                "df": df,
                "table_names": {name},
                "id_columns": {"payment_id"},
                "time_columns": set(),
                "joins": [],
            }
        ]
    )
    return agent, name


@pytest.fixture
def local_join_agent(tmp_path, monkeypatch):
    """A GuardedAgent on two made-up tables, to run a join locally."""
    monkeypatch.chdir(tmp_path)
    payments = pai.DataFrame(
        pd.DataFrame({"subscription_id": [1, 1, 2], "amount_usd": [10.0, 12.0, 100.0]})
    )
    subscriptions = pai.DataFrame(
        pd.DataFrame({"subscription_id": [1, 2], "plan": ["monthly", "annual"]})
    )
    to_subscriptions = {
        "column": "subscription_id",
        "to": "public.subscriptions.subscription_id",
        "kind": "many_to_one",
    }
    datasets = []
    for view, df, joins in (
        ("public.payments", payments, [to_subscriptions]),
        ("public.subscriptions", subscriptions, []),
    ):
        datasets.append(
            {
                "view": view,
                "name": df.schema.name,
                "df": df,
                "table_names": {df.schema.name},
                "id_columns": {"subscription_id"},
                "time_columns": set(),
                "joins": joins,
            }
        )
    return GuardedAgent(datasets), payments.schema.name, subscriptions.schema.name


def test_guarded_agent_runs_a_join_over_its_tables(local_join_agent):
    agent, payments, subscriptions = local_join_agent
    sql = (
        f"SELECT s.plan, SUM(p.amount_usd) AS revenue FROM {payments} p "
        f"JOIN {subscriptions} s ON s.subscription_id = p.subscription_id "
        "GROUP BY s.plan"
    )

    result = agent._execute_sql_query(sql)

    assert dict(zip(result["plan"], result["revenue"])) == {
        "monthly": 22.0,
        "annual": 100.0,
    }
    assert agent.queries == [sql]


def test_guarded_agent_runs_and_records_an_allowed_query(local_agent):
    agent, name = local_agent
    sql = f"SELECT method, SUM(amount_usd) AS revenue FROM {name} GROUP BY method"

    result = agent._execute_sql_query(sql)

    assert dict(zip(result["method"], result["revenue"])) == {
        "card": 22.0,
        "paypal": 100.0,
    }
    assert agent.queries == [sql]


def test_guarded_agent_blocks_a_join_on_other_columns(local_join_agent):
    # Review finding: a cross join counts every payment once per plan.
    agent, payments, subscriptions = local_join_agent
    sql = (
        f"SELECT s.plan, SUM(p.amount_usd) FROM {payments} p, {subscriptions} s "
        "GROUP BY s.plan"
    )

    with pytest.raises(GuardrailError, match="only on the keys"):
        agent._execute_sql_query(sql)
    assert agent.queries == []


def test_guarded_agent_runs_the_code(local_agent):
    agent, name = local_agent
    code = (
        f"df = execute_sql_query('SELECT SUM(amount_usd) AS total FROM {name}')\n"
        "result = {'type': 'number', 'value': float(df['total'].iloc[0])}"
    )

    result = agent.execute_code(code)

    assert result == {"type": "number", "value": 122.0}
    assert len(agent.queries) == 1
    assert agent.last_result.to_dict("list") == {"total": [122.0]}


def test_guarded_agent_keeps_only_the_last_runs_queries(local_agent):
    # A retry runs the code again: the failed run's queries don't count.
    agent, name = local_agent
    good = f"SELECT COUNT(*) AS n FROM {name}"
    failing = (
        f"execute_sql_query({good!r})\n"
        f"execute_sql_query('SELECT payment_id FROM {name}')"
    )
    retry = (
        f"df = execute_sql_query({good!r})\n"
        "result = {'type': 'number', 'value': int(df['n'].iloc[0])}"
    )

    # PandasAI wraps the GuardrailError of the second query.
    with pytest.raises(CodeExecutionError):
        agent.execute_code(failing)
    agent.execute_code(retry)

    assert agent.queries == [good]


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


def fake_dataset(view, ids, times, joins=()):
    """Return a made-up dataset on a fake dataframe."""
    name = view.split(".")[1]
    return {
        "view": view,
        "name": name,
        "df": FakeDataFrame(),
        "table_names": {name, view},
        "id_columns": set(ids),
        "time_columns": set(times),
        "joins": list(joins),
    }


def fake_datasets():
    """Payments, subscriptions, users and sessions, with the index joins."""
    to_users = {"column": "user_id", "to": "public.users.user_id"}
    return {
        "public.payments": fake_dataset(
            "public.payments",
            PAYMENT_IDS,
            {"payment_date"},
            [
                {
                    "column": "subscription_id",
                    "to": "public.subscriptions.subscription_id",
                    "kind": "many_to_one",
                }
            ],
        ),
        "public.subscriptions": fake_dataset(
            "public.subscriptions",
            {"subscription_id", "user_id"},
            {"start_date", "end_date"},
            [{**to_users, "kind": "one_to_one"}],
        ),
        "public.users": fake_dataset("public.users", {"user_id"}, {"signup_date"}),
        "public.sessions": fake_dataset(
            "public.sessions",
            {"session_id", "user_id"},
            {"session_date"},
            [{**to_users, "kind": "many_to_one"}],
        ),
    }


def make_fake_engine(
    response, queries=("SELECT SUM(amount_usd) FROM payments",), last_result=None
):
    """Return an engine_fn on fake tables, and the fake parts to inspect.

    The agent records the datasets it was built with as ``datasets``.
    """
    datasets = fake_datasets()
    agent = FakeAgent(response, queries, last_result)
    agent.datasets = None

    def agent_factory(in_play):
        agent.datasets = in_play
        return agent

    engine = make_engine(datasets, agent_factory=agent_factory)
    return engine, datasets["public.payments"]["df"], agent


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


@pytest.mark.parametrize(
    "response",
    [
        NumberResponse(float("nan")),
        DataFrameResponse(pd.DataFrame({"method": [], "revenue_usd": []})),
        DataFrameResponse(pd.DataFrame({"revenue_usd": [None]})),
    ],
)
def test_engine_answers_an_empty_period(response):
    # ok, with the query: Output replies "No data for that period."
    engine, _, _ = make_fake_engine(response)

    outcome = engine("Total revenue in 2024.", ["public.payments"], [])

    assert outcome["ok"] is True
    assert outcome["query"] == "SELECT SUM(amount_usd) FROM payments"


def test_engine_empty_period_still_needs_a_query():
    engine, _, _ = make_fake_engine(NumberResponse(float("nan")), queries=())

    outcome = engine("Total revenue in 2024.", ["public.payments"], [])

    assert outcome["ok"] is False


def test_engine_returns_not_ok_for_a_chart():
    engine, _, _ = make_fake_engine(ChartResponse("exports/charts/c.png", ""))

    outcome = engine("Revenue by month.", ["public.payments"], [])

    assert outcome["ok"] is False


@pytest.mark.parametrize("text", ["", "   \n"])
def test_engine_returns_not_ok_for_a_blank_result(text):
    engine, _, _ = make_fake_engine(StringResponse(text))

    outcome = engine("How many payments?", ["public.payments"], [])

    assert outcome["ok"] is False
    assert outcome["result"] == ""


def test_engine_raises_for_a_view_outside_v1():
    engine, _, _ = make_fake_engine(NumberResponse(1))

    with pytest.raises(KeyError):
        engine("How many tickets?", ["public.tickets"], [])


def test_engine_raises_for_no_table():
    # Triage never hands on an answer without tables: a backstop.
    engine, _, agent = make_fake_engine(NumberResponse(1))

    with pytest.raises(ValueError):
        engine("How much revenue?", [], [])
    assert agent.question is None


def test_engine_one_table_gets_no_joins():
    engine, _, agent = make_fake_engine(NumberResponse(1234.0))

    engine("Total revenue in August 2026.", ["public.payments"], [])

    assert [d["view"] for d in agent.datasets] == ["public.payments"]
    assert "Join" not in agent.question


def test_engine_two_tables_get_one_dataframe_each_and_their_join():
    engine, _, agent = make_fake_engine(NumberResponse(1234.0))

    outcome = engine(
        "Revenue by plan.", ["public.payments", "public.subscriptions"], []
    )

    assert [d["view"] for d in agent.datasets] == [
        "public.payments",
        "public.subscriptions",
    ]
    assert outcome["tables"] == ["public.payments", "public.subscriptions"]
    lines = agent.question.splitlines()
    start = lines.index("Join the tables only on these keys:")
    assert lines[start + 1 : start + 2] == [
        "- payments.subscription_id = subscriptions.subscription_id (many to one)"
    ]
    # Only the joins between the named tables: not subscriptions to users.
    assert "users.user_id" not in agent.question


def test_engine_three_tables_get_both_joins():
    # Revenue by region: payments joins users only through subscriptions.
    engine, _, agent = make_fake_engine(NumberResponse(1234.0))

    engine(
        "Revenue by region.",
        ["public.payments", "public.subscriptions", "public.users"],
        [],
    )

    assert len(agent.datasets) == 3
    joins = [line for line in agent.question.splitlines() if " = " in line]
    assert joins == [
        "- payments.subscription_id = subscriptions.subscription_id (many to one)",
        "- subscriptions.user_id = users.user_id (one to one)",
    ]
    # The joins come before the question.
    assert agent.question.endswith("Question: Revenue by region.")


def test_engine_says_when_tables_have_no_join():
    # Review finding: with no join line, the LLM made one up.
    engine, _, agent = make_fake_engine(NumberResponse(1234.0))

    engine("Revenue and sessions.", ["public.payments", "public.sessions"], [])

    assert "Join the tables only on these keys:" not in agent.question
    assert "These tables have no join between them: never join them" in agent.question


def test_engine_warns_that_joins_to_one_table_repeat_rows():
    # Review finding: trials and sessions both join users.
    engine, _, agent = make_fake_engine(NumberResponse(1.0))

    engine(
        "Sessions per subscriber.",
        ["public.subscriptions", "public.sessions", "public.users"],
        [],
    )

    assert "aggregate each on its own first" in agent.question


def test_join_lines_skip_a_join_to_a_table_not_named():
    datasets = fake_datasets()

    lines = join_lines([datasets["public.sessions"], datasets["public.payments"]])

    assert lines == []


def test_join_keys_are_the_joins_between_the_tables_as_pairs():
    datasets = fake_datasets()
    tables = ["public.payments", "public.subscriptions", "public.sessions"]

    keys = join_keys([datasets[table] for table in tables])

    assert keys == {
        frozenset(("payments.subscription_id", "subscriptions.subscription_id"))
    }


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
