"""The Router and the v1 table files, with a fake LLM.

Offline: no LLM calls. The questions are the made-up test questions.
"""

import logging
import re

import pytest

from ask_data_bot.graph import answer, make_graph
from ask_data_bot.triage.index import (
    TABLES_DIR,
    V1_NOTES,
    describe_tables,
    load_tables,
)
from ask_data_bot.triage.router import (
    RouterReply,
    UnknownTablesError,
    build_prompt,
    check_metric,
    check_route,
    load_prompt,
    make_router,
)
from ask_data_bot.verified.metrics import METRICS
from tests.test_graph import CHANNEL, fake_engine, fake_metrics, make_event

def made_up_table(table, summary, measure, column):
    """Return a made-up table, with one measure and one column."""
    return {
        "table": table,
        "summary": summary,
        "measures": [{"name": measure, "definition": "COUNT(*)."}],
        "columns": [{"name": column, "description": "A column."}],
    }


TABLES = [
    made_up_table("public.payments", "Revenue.", "revenue_usd", "amount_usd"),
    made_up_table("public.users", "Signups.", "signups", "country"),
    made_up_table("public.sessions", "Active users.", "active_users", "user_id"),
    made_up_table("public.trials", "Trial conversion.", "converted", "outcome"),
]
KNOWN = {table["table"] for table in TABLES}

# A table name such as public.payments, in prompt or note text.
TABLE_NAME = re.compile(r"\b[a-z_]+\.[a-z_]+\b")


class FakeLLM:
    """Stands in for ChatOpenAI: returns a fixed reply, or raises it.

    ``with_structured_output`` returns the fake itself, so ``invoke`` builds
    the reply with the schema the Router asked for, as the real model would.
    """

    def __init__(self, reply):
        self.reply = reply
        self.schema = None
        self.messages = None

    def with_structured_output(self, schema):
        self.schema = schema
        return self

    def invoke(self, messages):
        self.messages = messages
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.schema(**self.reply)


def reply(
    tables=(),
    assumptions=(),
    route=None,
    reason="",
    rewritten_question="Total revenue in August 2026.",
    missing=(),
    metric="",
):
    """Return a made-up LLM reply; the route follows the tables if not given."""
    if route is None:
        route = "exploratory" if tables else "refuse"
    return {
        "missing": list(missing),
        "tables": list(tables),
        "metric": metric,
        "assumptions": list(assumptions),
        "route": route,
        "reason": reason,
        "rewritten_question": rewritten_question,
    }


def prompt_tables():
    """Return the <tables> part of the prompt built from the real table files."""
    return build_prompt(load_tables()).split("<tables>")[1].split("</tables>")[0]


def table_section(tables, name):
    """Return one table's lines from the <tables> part of the prompt."""
    return tables.split(f"- {name}:")[1].split("\n- public.")[0]


# The v1 table files


def test_the_v1_tables_are_the_five_public_tables():
    names = [table["table"] for table in load_tables()]
    assert names == [
        "public.payments",
        "public.sessions",
        "public.subscriptions",
        "public.trials",
        "public.users",
    ]


def test_every_table_file_has_the_keys_triage_and_the_engine_read():
    # One file per table is the single source: a missing key would break
    # Triage or the Engine.
    paths = sorted(TABLES_DIR.glob("*.yaml"))
    for path, table in zip(paths, load_tables(), strict=True):
        schema, name = table["table"].split(".")
        assert schema == "public", path.name
        # The file, PandasAI's dataset and the table share one name.
        assert name == path.stem == table["name"] == table["source"]["table"]
        assert table["summary"].strip(), path.name
        assert table["description"].strip(), path.name
        # Optional: a list of one-line rules for the Engine, and notes for people.
        for key in ("rules", "notes"):
            items = table.get(key, [])
            assert isinstance(items, list), (path.name, key)
            assert all(isinstance(item, str) and item.strip() for item in items)
        assert table["measures"], path.name
        for measure in table["measures"]:
            assert re.fullmatch(r"[a-z_]+", measure["name"]), measure
            assert measure["definition"].strip(), measure
        assert table["columns"], path.name


def test_no_summary_promises_another_tables_data():
    # A summary that promised another table's data sent Triage to one table
    # that couldn't answer.
    for table in load_tables():
        summary = " ".join(table["summary"].split())
        assert set(TABLE_NAME.findall(summary)) <= {table["table"]}, summary
    text = " ".join(" ".join(t["summary"].split()) for t in load_tables())
    for claim in ("trial users", "tenure", "missed_monthly_renewals"):
        assert claim not in text


def test_measure_and_column_names_are_unique_in_each_table():
    for table in load_tables():
        measures = [measure["name"] for measure in table["measures"]]
        columns = [column["name"] for column in table["columns"]]
        assert len(set(measures)) == len(measures), table["table"]
        assert len(set(columns)) == len(columns), table["table"]


def test_joins_are_the_index_joins_between_v1_tables():
    # Each join once, in the file of the table it starts from.
    found = set()
    columns = {
        table["table"]: {column["name"] for column in table["columns"]}
        for table in load_tables()
    }
    for table in load_tables():
        for join in table.get("joins", []):
            to_table, to_column = join["to"].rsplit(".", 1)
            assert join["column"] in columns[table["table"]], join
            assert to_column in columns[to_table], join
            assert join["kind"] in ("many_to_one", "one_to_one"), join
            found.add((f"{table['table']}.{join['column']}", join["to"], join["kind"]))
    assert found == {
        ("public.payments.subscription_id", "public.subscriptions.subscription_id",
         "many_to_one"),
        ("public.sessions.user_id", "public.users.user_id", "many_to_one"),
        ("public.subscriptions.user_id", "public.users.user_id", "one_to_one"),
        ("public.trials.user_id", "public.users.user_id", "one_to_one"),
    }


def test_load_tables_reads_every_file_in_name_order(tmp_path):
    (tmp_path / "b.yaml").write_text("table: public.b\n", encoding="utf-8")
    (tmp_path / "a.yaml").write_text("table: public.a\n", encoding="utf-8")
    (tmp_path / "README.md").write_text("Not a table.", encoding="utf-8")
    assert load_tables(tmp_path) == [{"table": "public.a"}, {"table": "public.b"}]


def test_describe_tables_lists_the_measures_then_the_columns():
    text = describe_tables([TABLES[2]])
    assert text == (
        "- public.sessions: Active users.\n"
        "  Measures:\n"
        "  - active_users: COUNT(*).\n"
        "  Columns:\n"
        "  - user_id: A column."
    )


def test_describe_tables_lists_the_joins_last():
    table = {
        **TABLES[0],
        "joins": [
            {
                "column": "subscription_id",
                "to": "public.subscriptions.subscription_id",
                "kind": "many_to_one",
            }
        ],
    }
    assert describe_tables([table]).endswith(
        "  Columns:\n"
        "  - amount_usd: A column.\n"
        "  Joins:\n"
        "  - subscription_id → public.subscriptions.subscription_id"
    )


def test_table_names_in_the_examples_and_notes_are_v1_tables():
    # Catches a table file renamed or removed.
    names = {table["table"] for table in load_tables()}
    examples = load_prompt("system.md").split("# Examples")[1]
    used = set(TABLE_NAME.findall(examples))
    for note in V1_NOTES:
        used |= set(TABLE_NAME.findall(note))
    assert used, "no table names found: the test would check nothing"
    assert used <= names


# The prompts


def test_prompt_has_every_table_with_its_measures_and_columns():
    # Triage matches on the same measures the Engine defines.
    tables = prompt_tables()
    for table in load_tables():
        section = table_section(tables, table["table"])
        summary = " ".join(table["summary"].split())
        assert tables.count(f"- {table['table']}: {summary}\n") == 1
        measures = section.split("  Measures:\n")[1].split("  Columns:\n")[0]
        for measure in table["measures"]:
            definition = " ".join(measure["definition"].split())
            assert f"  - {measure['name']}: {definition}\n" in measures
        for column in table["columns"]:
            description = " ".join(column["description"].split())
            assert f"  - {column['name']}: {description}" in section
    # No marts or ml table is offered.
    prompt = build_prompt(load_tables())
    assert "marts." not in prompt
    assert "ml." not in prompt


def test_prompt_shows_every_join_of_the_table_files():
    # For revenue by region Triage must see that payments reaches users only
    # through subscriptions.
    tables = prompt_tables()
    assert table_section(tables, "public.payments").endswith(
        "  Joins:\n  - subscription_id → public.subscriptions.subscription_id"
    )
    subscriptions = table_section(tables, "public.subscriptions")
    assert "  - user_id → public.users.user_id" in subscriptions
    assert "Joins:" not in tables.split("- public.users:")[1]


def test_prompt_never_says_what_v1_answers():
    prompt = build_prompt(TABLES)
    contract = prompt.split("# Output Contract")[1]
    assert not TABLE_NAME.search(contract)
    assert "not in the bot yet" not in prompt.lower()


def test_prompt_has_no_notes_and_no_churn_note():
    assert V1_NOTES == ()
    prompt = build_prompt(TABLES)
    notes = prompt.split("<notes>")[1].split("</notes>")[0]
    assert notes.strip() == "(none)"
    assert "churn" not in prompt.lower()
    # Every placeholder was filled.
    assert "{" not in prompt and "}" not in prompt


def test_prompt_has_the_notes_when_there_are_some(monkeypatch):
    monkeypatch.setattr(
        "ask_data_bot.triage.router.V1_NOTES", ("Made-up note one.", "Note two.")
    )
    notes = build_prompt(TABLES).split("<notes>")[1].split("</notes>")[0]
    assert notes.strip() == "- Made-up note one.\n- Note two."


def test_prompt_has_the_analysis_date():
    section = build_prompt(TABLES).split("# Analysis date")[1].split("# Tables")[0]
    assert "2026-09-24" in section
    assert "Last month is August 2026." in section


def test_prompt_lists_every_verified_metric_with_its_table():
    metrics = build_prompt(TABLES).split("<metrics>")[1].split("</metrics>")[0]
    for metric_id, metric in METRICS.items():
        assert f"- {metric_id} ({metric['table']}): " in metrics


def test_examples_are_not_the_hand_checked_questions():
    # Q1, Q5 and the near misses in docs/MVP.md test matching, not memory.
    examples = load_prompt("system.md").split("# Examples")[1].lower()
    for question in (
        "how much revenue did we make last month?",
        "what was revenue by payment method last month?",
        "how many users do we have?",
    ):
        assert question not in examples
    assert "marketing" not in examples.split("# output")[0]


def test_metric_ids_in_the_examples_are_in_the_list():
    prompt = load_prompt("system.md")
    examples = prompt.split("# Examples")[1].split("# Output")[0]
    used = set(re.findall(r"metric: (\w+)", examples))
    assert used and used <= set(METRICS)


def test_question_goes_in_the_user_message_not_the_prompt():
    llm = FakeLLM(reply())
    make_router(llm, TABLES)("Which marketing channel?")
    (system_role, system_text), (user_role, user_text) = llm.messages
    assert (system_role, user_role) == ("system", "human")
    assert "Which marketing channel?" not in system_text
    assert user_text.startswith("# Request")
    assert "<question>\nWhich marketing channel?\n</question>" in user_text


def test_question_with_braces_is_kept_as_typed():
    llm = FakeLLM(reply())
    make_router(llm, TABLES)("Revenue {by plan}?")
    assert "Revenue {by plan}?" in llm.messages[1][1]


# The checks, in code


@pytest.mark.parametrize(
    "kwargs, expected",
    [
        ({"tables": ["public.users"]}, ("exploratory", ["public.users"], "")),
        # The same table twice is one table.
        (
            {"tables": ["public.trials", "public.trials"]},
            ("exploratory", ["public.trials"], ""),
        ),
        # Several tables, in the LLM's order: the Engine joins them.
        (
            {"tables": ["public.payments", "public.users"]},
            ("exploratory", ["public.payments", "public.users"], ""),
        ),
        (
            {"tables": ["public.payments", "public.sessions", "public.users"]},
            ("exploratory", ["public.payments", "public.sessions", "public.users"], ""),
        ),
        # The LLM's reason is only for refusals.
        (
            {"tables": ["public.payments"], "reason": "x"},
            ("exploratory", ["public.payments"], ""),
        ),
        # A refusal wins over its tables and keeps its reason, stripped.
        (
            {"tables": ["public.users"], "route": "refuse", "reason": " No channels. "},
            ("refuse", [], "No channels."),
        ),
        ({"reason": "No tickets."}, ("refuse", [], "No tickets.")),
        # Even with a table outside the list.
        (
            {"tables": ["public.weather"], "route": "refuse", "reason": "no weather."},
            ("refuse", [], "no weather."),
        ),
        # An answer with no tables is refused, without the reason.
        ({"route": "exploratory", "reason": "Should not show."}, ("refuse", [], "")),
        # An answer with a missing part is refused (question 5).
        (
            {
                "tables": ["public.users"],
                "missing": ["marketing channel"],
                "reason": " we don't record marketing channels. ",
            },
            ("refuse", [], "we don't record marketing channels."),
        ),
        ({"tables": ["public.users"], "missing": ["x"]}, ("refuse", [], "")),
        (
            {
                "tables": ["public.payments"],
                "route": "verified",
                "metric": "revenue_last_month",
                "missing": ["region"],
                "reason": "no region on payments.",
            },
            ("refuse", [], "no region on payments."),
        ),
        # Blank parts are ignored; a placeholder such as "none" still refuses
        # (no list of placeholder words in code: the safer side).
        (
            {"tables": ["public.users"], "missing": ["", "  "]},
            ("exploratory", ["public.users"], ""),
        ),
        ({"tables": ["public.payments"], "missing": ["none"]}, ("refuse", [], "")),
    ],
)
def test_check_route(kwargs, expected):
    assert check_route(RouterReply(**reply(**kwargs)), KNOWN) == expected


def test_missing_comes_first_in_the_reply():
    # The model writes the fields in order, so it names gaps before tables.
    assert list(RouterReply.model_fields)[0] == "missing"


def test_llm_route_outside_the_three_fails():
    # The graph trusts the route, so the reply schema is its only check.
    with pytest.raises(ValueError):
        RouterReply(**reply(tables=["public.payments"], route="maybe"))


def test_missing_prompt_file_fails_at_startup(monkeypatch, tmp_path):
    monkeypatch.setattr("ask_data_bot.triage.router.PROMPTS_DIR", tmp_path)
    with pytest.raises(FileNotFoundError):
        make_router(FakeLLM(reply()), TABLES)


@pytest.mark.parametrize(
    "names",
    [
        ["payments"],
        ["marts.user_revenue_summary"],
        ["marts.user_activity_metrics"],
        ["ml.trial_snapshot"],
        ["ml.trial_snapshot_latest"],
        ["public.payments", "x"],
    ],
)
def test_unknown_name_in_an_answer_raises(names):
    bad = RouterReply(**reply(tables=names, route="exploratory"))
    known = {table["table"] for table in load_tables()}
    with pytest.raises(UnknownTablesError) as error:
        check_route(bad, known)
    # The names go with the error, so the graph can log them.
    assert error.value.tables == [name for name in names if name not in known]


# The verified route, in code


@pytest.mark.parametrize(
    "tables, route, metric, expected",
    [
        *[([METRICS[m]["table"]], "verified", m, m) for m in sorted(METRICS)],
        (["public.users"], "verified", " total_users ", "total_users"),
        # Not a listed ID on exactly its own table: exploratory.
        (["public.payments"], "verified", "total_users", ""),
        (["public.users"], "verified", "revenue_last_month", ""),
        (["public.payments"], "verified", "revenue_by_method", ""),
        (["public.payments"], "verified", "", ""),
        (["public.payments"], "verified", "Revenue_Last_Month", ""),
        (["public.payments", "public.users"], "verified", "total_revenue", ""),
        # A metric with an exploratory route is ignored.
        (["public.payments"], "exploratory", "total_revenue", ""),
    ],
)
def test_check_metric(tables, route, metric, expected):
    llm_reply = RouterReply(**reply(tables=tables, route=route, metric=metric))
    route, checked, _ = check_route(llm_reply, KNOWN)
    assert route == "exploratory"
    assert check_metric(llm_reply, checked) == expected


# The Router


def test_verified_hands_on_the_metric_and_its_fixed_reading():
    # The LLM's rewrite and readings are dropped: the stored query never
    # followed them (July could show next to August's number).
    llm = FakeLLM(
        reply(
            ["public.payments"],
            ["Revenue means refunds too."],
            route="verified",
            metric="revenue_last_month",
            rewritten_question="Total revenue in July 2026.",
        )
    )
    decision = make_router(llm, TABLES)("How much revenue did we make in July?")
    assert decision == {
        "route": "verified",
        "tables": ["public.payments"],
        "rewritten_question": METRICS["revenue_last_month"]["read_as"],
        "assumptions": [],
        "reason": "",
        "metric": "revenue_last_month",
        "llm_tables": ["public.payments"],
    }


def test_failed_verified_hands_on_an_exploratory_answer():
    llm = FakeLLM(reply(["public.payments"], route="verified", metric="total_users"))
    decision = make_router(llm, TABLES)("How much revenue did we make last month?")
    assert decision["route"] == "exploratory"
    assert decision["metric"] == ""
    assert decision["tables"] == ["public.payments"]
    assert decision["rewritten_question"] == "Total revenue in August 2026."


def test_answer_hands_on_the_rewrite_tables_and_assumptions():
    llm = FakeLLM(reply(["public.payments"], ["Revenue means payments."]))
    decision = make_router(llm, TABLES)("How much revenue did we make last month?")
    assert decision == {
        "route": "exploratory",
        "tables": ["public.payments"],
        "rewritten_question": "Total revenue in August 2026.",
        "assumptions": ["Revenue means payments."],
        "reason": "",
        "metric": "",
        "llm_tables": ["public.payments"],
    }
    assert llm.schema is RouterReply


def test_answer_without_a_rewrite_keeps_the_question():
    llm = FakeLLM(reply(["public.payments"], rewritten_question="  "))
    decision = make_router(llm, TABLES)("How much revenue last month?")
    assert decision["rewritten_question"] == "How much revenue last month?"


@pytest.mark.parametrize(
    "tables, missing",
    [
        # The LLM refused.
        ([], []),
        # An answer with a gap: code refuses, and nothing leaks to the Engine.
        (["public.users"], ["marketing channel"]),
    ],
)
def test_refusal_hands_on_only_the_reason(tables, missing):
    llm = FakeLLM(
        reply(
            tables,
            ["Channel means signup device."],
            reason="We have no marketing channel data.",
            rewritten_question="Signups by marketing channel.",
            missing=missing,
        )
    )
    decision = make_router(llm, TABLES)("Which marketing channel works best?")
    assert decision == {
        "route": "refuse",
        "tables": [],
        "rewritten_question": "",
        "assumptions": [],
        "reason": "We have no marketing channel data.",
        "metric": "",
        # The names the LLM gave go on, so the log can explain a refusal.
        "llm_tables": tables,
    }


# The whole flow


def build_with_router(llm):
    """Build the graph with the real Router on a fake LLM and the real tables."""
    router = make_router(llm, load_tables())
    return make_graph(router, fake_engine, fake_metrics, {CHANNEL})


@pytest.mark.parametrize(
    "names",
    [
        ["public.payments"],
        ["public.trials"],
        # Revenue by region names payments, subscriptions and users.
        ["public.payments", "public.subscriptions", "public.users"],
    ],
)
def test_flow_answers_with_the_router(names):
    graph = build_with_router(FakeLLM(reply(names)))
    text = answer(graph, make_event("<@U000BOT> Revenue by region last month?"))
    assert text.startswith("🔍")
    assert ", ".join(f"`{name}`" for name in names) in text


@pytest.mark.parametrize(
    "metric, label",
    [
        ("total_users", "✅"),
        # A failed verified check goes to the Engine.
        ("total_revenue", "🔍"),
    ],
)
def test_flow_verified_with_the_router(metric, label):
    llm = FakeLLM(reply(["public.users"], route="verified", metric=metric))
    text = answer(build_with_router(llm), make_event("<@U000BOT> How many users?"))
    assert text.startswith(label)


def test_flow_refusals_with_the_router():
    graph = build_with_router(FakeLLM(reply(reason="No channel data.")))
    text = answer(graph, make_event("<@U000BOT> Which marketing channel?"))
    assert text == "We don't have that data: No channel data."
    graph = build_with_router(FakeLLM(reply(route="exploratory")))
    text = answer(graph, make_event("<@U000BOT> Which marketing channel?"))
    assert text == "We don't have that data."
    gap = reply(["public.users"], missing=["channel"], reason="no channel data.")
    graph = build_with_router(FakeLLM(gap))
    text = answer(graph, make_event("<@U000BOT> Which marketing channel?"))
    assert text == "We don't have that data: no channel data."


def test_flow_logs_the_llm_tables_of_a_code_refusal(caplog):
    llm = FakeLLM(reply(["public.trials", "public.users"], missing=["channel"]))
    with caplog.at_level(logging.INFO, logger="ask_data_bot"):
        answer(
            build_with_router(llm),
            make_event("<@U000BOT> Trial conversion by channel?"),
        )
    lines = [r.getMessage() for r in caplog.records if "step=triage" in r.getMessage()]
    assert len(lines) == 1
    assert "decision=refuse tables=-" in lines[0]
    assert "llm_tables=public.trials,public.users" in lines[0]


@pytest.mark.parametrize(
    "bad_reply",
    [RuntimeError("LLM down"), reply(["public.weather"])],
)
def test_flow_bad_llm_reply_becomes_couldnt_answer(bad_reply):
    graph = build_with_router(FakeLLM(bad_reply))
    text = answer(graph, make_event("<@U000BOT> How many active users?"))
    assert text.startswith("I couldn't answer this.")
