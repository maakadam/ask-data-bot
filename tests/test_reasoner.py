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
from pandasai.exceptions import CodeExecutionError
from pandasai.helpers.sql_sanitizer import is_sql_query_safe

from ask_data_bot.engine.guardrails import GuardrailError, without_comments
from ask_data_bot.output.formatter import format_result
from ask_data_bot.engine.reasoner import (
    GuardedAgent,
    join_keys,
    make_engine,
    with_connecting_tables,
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


PAID = pd.DataFrame(
    {"method": ["card", "card", "paypal"], "amount_usd": [10.0, 12.0, 100.0]}
)
TWO_SUMS = pd.DataFrame({"revenue": [1.0, 2.0], "refunds": [3.0, 4.0]})


@pytest.mark.parametrize(
    "value, columns, first_column",
    [
        # Group labels, from a Series or a DataFrame.
        (
            PAID.groupby("method")["amount_usd"].sum(),
            ["method", "amount_usd"],
            ["card", "paypal"],
        ),
        (
            PAID.groupby("method").sum(),
            ["method", "amount_usd"],
            ["card", "paypal"],
        ),
        # A sum over several columns has their names as its unnamed index.
        (TWO_SUMS.sum(), None, ["revenue", "refunds"]),
        # A sorted table has a plain index, not a group label: it's dropped.
        (
            PAID.sort_values("amount_usd", ascending=False),
            ["method", "amount_usd"],
            ["paypal", "card", "card"],
        ),
    ],
)
def test_raw_result_keeps_labels_and_drops_row_numbers(value, columns, first_column):
    result = raw_result(DataFrameResponse(value))
    assert list(result.iloc[:, 0]) == first_column
    if columns:
        assert list(result.columns) == columns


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
    assert agent.queries == [without_comments(sql)]


def test_guarded_agent_runs_and_records_an_allowed_query(local_agent):
    agent, name = local_agent
    sql = f"SELECT method, SUM(amount_usd) AS revenue FROM {name} GROUP BY method"

    result = agent._execute_sql_query(sql)

    assert dict(zip(result["method"], result["revenue"])) == {
        "card": 22.0,
        "paypal": 100.0,
    }
    assert agent.queries == [without_comments(sql)]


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


def test_guarded_agent_runs_a_query_with_comments(local_agent):
    # PandasAI refuses any query with a comment as malicious: issue #33.
    agent, name = local_agent
    sql = (
        "-- revenue by method\n"
        f"SELECT method, SUM(amount_usd) AS revenue FROM {name} "
        "/* all time */ GROUP BY method -- grouped"
    )

    result = agent._execute_sql_query(sql)

    assert dict(zip(result["method"], result["revenue"])) == {
        "card": 22.0,
        "paypal": 100.0,
    }
    assert "--" not in agent.queries[0] and "/*" not in agent.queries[0]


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

    assert agent.queries == [without_comments(good)]


def test_guarded_agent_counts_tries_and_names_each_error(local_agent):
    # The log shows why each try failed: the guardrail rule, else the type.
    agent, name = local_agent
    breaks_a_rule = f"execute_sql_query('SELECT payment_id FROM {name}')"
    crashes = "result = 1 / 0"

    for code in (breaks_a_rule, crashes):
        with pytest.raises(CodeExecutionError):
            agent.execute_code(code)

    assert agent.tries == 2
    assert agent.errors == ["aggregates", "ZeroDivisionError"]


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

    def __init__(self, response, queries, last_result=None, errors=()):
        self.response = response
        self.planned_queries = queries
        self.planned_result = last_result
        self.queries = []
        self.last_result = None
        self.question = None
        self.errors = list(errors)
        self.tries = len(self.errors) + 1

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
    response,
    queries=("SELECT SUM(amount_usd) FROM payments",),
    last_result=None,
    errors=(),
):
    """Return an engine_fn on fake tables, and the fake parts to inspect.

    The agent records the datasets it was built with as ``datasets``.
    """
    datasets = fake_datasets()
    agent = FakeAgent(response, queries, last_result, errors)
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


def test_engine_rate_rounded_in_python_keeps_its_pct_name():
    # Review finding: a rate rounded by the generated code showed bare, so
    # Output couldn't add the % sign.
    cell = pd.DataFrame({"churn_rate_pct": [Decimal("0.83544")]})
    engine, _, _ = make_fake_engine(NumberResponse(0.835), last_result=cell)

    outcome = engine("Annual churn rate in August 2026.", ["public.payments"], [])

    assert format_result(outcome["result"]) == "churn_rate_pct: 0.835%"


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
    assert "never a chart or plot" in agent.question
    assert agent.question.endswith("Question: How much revenue did we make last month?")
    assert df.queries == []  # no lookup, at startup or per question


QUERY = ("SELECT SUM(amount_usd) FROM payments",)


@pytest.mark.parametrize(
    "response, queries",
    [
        # PandasAI gave up.
        (ErrorResponse(), QUERY),
        (ChartResponse("exports/charts/c.png", ""), QUERY),
        (StringResponse(""), QUERY),
        (StringResponse("   \n"), QUERY),
        # No query ran: a number the code made up, or read from sample rows.
        (NumberResponse(1234), ()),
        # An empty period still needs a query.
        (NumberResponse(float("nan")), ()),
    ],
)
def test_engine_returns_not_ok(response, queries):
    engine, _, _ = make_fake_engine(response, queries=queries)

    outcome = engine("How many payments?", ["public.payments"], [])

    assert outcome["ok"] is False
    assert outcome["result"] == ""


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
    assert format_result(outcome["result"]) == "No data for that period."


def test_engine_raises_for_a_table_it_has_not_loaded():
    # The graph turns this into couldn't answer.
    engine, _, _ = make_fake_engine(NumberResponse(1))

    with pytest.raises(KeyError):
        engine("How many tickets?", ["public.tickets"], [])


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
    # Review finding: with no join line, the LLM made one up. Since the
    # connecting tables are added, only a table no join reaches gets this.
    datasets = {
        **fake_datasets(),
        "public.trials": fake_dataset("public.trials", {"trial_id"}, set()),
    }
    agent = FakeAgent(NumberResponse(1234.0), ("SELECT 1",))
    engine = make_engine(datasets, agent_factory=lambda in_play: agent)

    engine("Revenue and trials.", ["public.payments", "public.trials"], [])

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


def test_join_keys_are_the_joins_between_the_tables_as_pairs():
    datasets = fake_datasets()
    tables = ["public.payments", "public.subscriptions", "public.sessions"]

    keys = join_keys([datasets[table] for table in tables])

    assert keys == {
        frozenset(("payments.subscription_id", "subscriptions.subscription_id"))
    }


@pytest.mark.parametrize("assumptions", [["Revenue means payments."], []])
def test_engine_gets_triage_assumptions_only_when_there_are_some(assumptions):
    engine, _, agent = make_fake_engine(NumberResponse(1234.0))

    engine("Total revenue in August 2026.", ["public.payments"], assumptions)

    assert ("- Revenue means payments." in agent.question) == bool(assumptions)
    assert ("assumptions" in agent.question) == bool(assumptions)
    assert agent.question.endswith("Question: Total revenue in August 2026.")


@pytest.mark.parametrize(
    "response, queries, why",
    [
        (ErrorResponse(), QUERY, "error_response"),
        (NumberResponse(1234), (), "no_query"),
        (ChartResponse("exports/charts/c.png", ""), QUERY, "chart_or_blank"),
        (StringResponse(" "), QUERY, "chart_or_blank"),
    ],
)
def test_engine_logs_why_it_gave_no_answer(response, queries, why):
    engine, _, _ = make_fake_engine(
        response, queries=queries, errors=("ids", "join")
    )

    outcome = engine("How many payments?", ["public.payments"], [])

    assert outcome["log"] == {
        "added": "-",
        "tries": 3,
        "errors": "ids,join",
        "why": why,
    }


def test_engine_logs_its_tries_with_an_answer():
    engine, _, _ = make_fake_engine(NumberResponse(1234.0), errors=("aggregates",))

    outcome = engine("How many payments?", ["public.payments"], [])

    assert outcome["ok"] is True
    assert outcome["log"] == {"added": "-", "tries": 2, "errors": "aggregates"}


def test_a_query_without_comments_passes_pandasais_own_check():
    # Issue #33: pandasai 3.0.0's SQL loader refuses a commented query as
    # malicious (MaliciousQueryError), on every retry.
    sql = (
        "SELECT COUNT(subscription_id) AS n FROM subscriptions "
        "WHERE plan IN ('monthly', 'annual') -- paid only"
    )

    assert not is_sql_query_safe(sql, "postgres")
    assert is_sql_query_safe(without_comments(sql), "postgres")


@pytest.mark.parametrize(
    "named, expected",
    [
        # Already joined, or one table: nothing to add.
        (["public.payments"], ["public.payments"]),
        (
            ["public.payments", "public.subscriptions"],
            ["public.payments", "public.subscriptions"],
        ),
        # Payments reaches users only through subscriptions (issue #33).
        (
            ["public.payments", "public.users"],
            ["public.payments", "public.users", "public.subscriptions"],
        ),
        (
            ["public.users", "public.payments"],
            ["public.users", "public.payments", "public.subscriptions"],
        ),
        # Two steps: sessions to payments through users and subscriptions.
        (
            ["public.sessions", "public.payments"],
            [
                "public.sessions",
                "public.payments",
                "public.subscriptions",
                "public.users",
            ],
        ),
    ],
)
def test_with_connecting_tables_adds_the_tables_on_the_join_path(named, expected):
    assert with_connecting_tables(named, fake_datasets()) == expected


def test_with_connecting_tables_leaves_a_table_no_join_reaches():
    datasets = {
        **fake_datasets(),
        "public.trials": fake_dataset("public.trials", {"trial_id"}, set()),
    }

    tables = with_connecting_tables(["public.payments", "public.trials"], datasets)

    assert tables == ["public.payments", "public.trials"]


def test_engine_adds_the_connecting_table_and_its_joins():
    # Revenue by region named without subscriptions: the Engine adds it.
    join = (
        "SELECT SUM(p.amount_usd) FROM payments p "
        "JOIN subscriptions s ON s.subscription_id = p.subscription_id "
        "JOIN users u ON u.user_id = s.user_id WHERE u.country = 'US'"
    )
    engine, _, agent = make_fake_engine(NumberResponse(1234.0), queries=(join,))

    outcome = engine("Revenue from US users.", ["public.payments", "public.users"], [])

    assert [d["view"] for d in agent.datasets] == [
        "public.payments",
        "public.users",
        "public.subscriptions",
    ]
    assert outcome["tables"] == [
        "public.payments",
        "public.users",
        "public.subscriptions",
    ]
    assert outcome["log"]["added"] == "public.subscriptions"
    joins = [line for line in agent.question.splitlines() if " = " in line]
    assert joins == [
        "- payments.subscription_id = subscriptions.subscription_id (many to one)",
        "- subscriptions.user_id = users.user_id (one to one)",
    ]


def test_engine_question_has_the_general_sql_rules_once():
    # Said once here, not in every table's description; they match the
    # guardrail (aggregates, IDs counted, no raw timestamp key, WITH allowed).
    engine, _, agent = make_fake_engine(NumberResponse(1.0))

    engine(
        "Revenue by region.",
        ["public.payments", "public.subscriptions", "public.users"],
        [],
    )

    lines = agent.question.splitlines()
    rules = lines[lines.index("SQL rules:") + 1 : lines.index("SQL rules:") + 7]
    assert rules == [
        "- A period includes its start and excludes its end: date >= start AND "
        "date < end.",
        "- Count only what happened by the analysis date (payments, signups, "
        "sessions, starts): date < DATE '2026-09-25'. A later end_date is a "
        "scheduled end: still active.",
        "- Return only aggregates, never single rows. IDs only inside COUNT.",
        "- Never group by a raw timestamp: use DATE_TRUNC('month', date), "
        "date::date or EXTRACT(YEAR FROM date).",
        "- WITH and window functions are fine.",
        "- Give a rate or share as a percent, 100.0 * part / whole (53.32, not "
        "0.5332), in a column whose name ends in _pct.",
    ]
    assert agent.question.count("Return only aggregates") == 1


def test_engine_based_on_leaves_out_an_added_table_no_query_read():
    # Review finding: one query per table never read subscriptions.
    queries = ("SELECT SUM(amount_usd) FROM payments", "SELECT COUNT(*) FROM users")
    engine, _, agent = make_fake_engine(NumberResponse(1.0), queries=queries)

    outcome = engine("Revenue and users.", ["public.payments", "public.users"], [])

    assert len(agent.datasets) == 3
    assert outcome["tables"] == ["public.payments", "public.users"]
    assert outcome["log"]["added"] == "public.subscriptions"
