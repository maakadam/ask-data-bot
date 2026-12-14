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


def check(**kwargs):
    """Run check_route on a made-up reply."""
    return check_route(RouterReply(**reply(**kwargs)), KNOWN)


# The v1 table files


def test_the_v1_tables_are_the_five_public_tables():
    names = [table["table"] for table in load_tables()]
    # Item 16: only the public base tables are v1, one file each.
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
        assert table["rules"].startswith("Rules:"), path.name
        assert table["measures"], path.name
        for measure in table["measures"]:
            assert re.fullmatch(r"[a-z_]+", measure["name"]), measure
            assert measure["definition"].strip(), measure
        assert table["columns"], path.name


def test_no_summary_promises_another_tables_data():
    # Item 16 review: the index descriptions sent Triage to data one table
    # can't give (trial users on sessions, tenure bands and monthly churn from
    # payments on subscriptions), so a question matched one table and the
    # Engine answered without the data.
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
    # Item 17: ai-analyst-start's index joins between public tables, each
    # once, in the file of the table it starts from.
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


def test_describe_tables_lists_every_table():
    text = describe_tables(TABLES)
    lines = text.splitlines()
    assert "- public.payments: Revenue." in lines
    assert "- public.sessions: Active users." in lines
    # One unindented line per table; the measure and column lines are indented.
    assert len([line for line in lines if line.startswith("- ")]) == len(TABLES)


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


def test_prompt_shows_every_join_of_the_table_files():
    # Item 17: Triage sees how tables connect, so for revenue by region it
    # names subscriptions too, the table between payments and users.
    tables = build_prompt(load_tables()).split("<tables>")[1].split("</tables>")[0]
    payments = tables.split("- public.payments:")[1].split("\n- public.")[0]
    assert payments.endswith(
        "  Joins:\n  - subscription_id → public.subscriptions.subscription_id"
    )
    subscriptions = tables.split("- public.subscriptions:")[1].split("\n- public.")[0]
    assert "  - user_id → public.users.user_id" in subscriptions
    users = tables.split("- public.users:")[1]
    assert "Joins:" not in users
    rules = " ".join(build_prompt(TABLES).split("# Rules")[1].split("# Verified")[0].split())
    assert "Tables combine only through the joins listed under them" in rules
    assert "also list the tables whose joins connect them" in rules


def test_describe_tables_lists_the_measures_then_the_columns():
    text = describe_tables([TABLES[2]])
    assert text == (
        "- public.sessions: Active users.\n"
        "  Measures:\n"
        "  - active_users: COUNT(*).\n"
        "  Columns:\n"
        "  - user_id: A column."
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


def test_prompt_lists_every_v1_table_in_one_list():
    prompt = build_prompt(load_tables())
    tables = prompt.split("<tables>")[1].split("</tables>")[0]
    for table in (
        "public.payments",
        "public.users",
        "public.sessions",
        "public.trials",
        "public.subscriptions",
    ):
        assert f"- {table}:" in tables
    # No split into "in the bot" and "not yet": the LLM only matches.
    assert "not in the bot yet" not in prompt.lower()
    # No marts or ml table is offered, the excluded one included.
    assert "marts." not in prompt
    assert "ml." not in prompt


def test_prompt_has_the_measures_and_columns_of_every_table():
    # Item 11: the LLM sees each table's columns, so it can see that no table
    # has, say, a marketing-channel column. Item 16: it sees the measures from
    # the same file as the Engine, with their definitions, so "active users"
    # matches active_users (names alone didn't: the hand check of item 16).
    tables = build_prompt(load_tables()).split("<tables>")[1].split("</tables>")[0]
    for table in load_tables():
        section = tables.split(f"- {table['table']}:")[1].split("\n- public.")[0]
        summary = " ".join(table["summary"].split())
        assert tables.count(f"- {table['table']}: {summary}\n") == 1
        measures = section.split("  Measures:\n")[1].split("  Columns:\n")[0]
        for measure in table["measures"]:
            definition = " ".join(measure["definition"].split())
            assert f"  - {measure['name']}: {definition}\n" in measures
        for column in table["columns"]:
            description = " ".join(column["description"].split())
            assert f"  - {column['name']}: {description}" in section
    sessions = tables.split("- public.sessions:")[1].split("\n- public.")[0]
    assert "  - active_users: COUNT(DISTINCT user_id) of the sessions" in sessions
    assert "monthly active users" in sessions
    prompt = build_prompt(TABLES)
    assert "Match by the table descriptions, measures and columns" in prompt
    assert "Each table lists its measures and its columns." in prompt
    assert "no listed measure or column holds" in prompt
    # Item 16 hand check: "active users" was both read as active_users under
    # assumptions and listed as missing, so code refused.
    rules = " ".join(prompt.split())
    assert "A part that a listed measure or column holds is never missing" in rules
    assert "note the reading under assumptions" in rules


def test_prompt_never_says_what_v1_answers():
    prompt = build_prompt(TABLES)
    contract = prompt.split("# Output Contract")[1]
    assert not TABLE_NAME.search(contract)
    assert "not in the bot yet" not in prompt.lower()


def test_prompt_has_no_notes_and_no_churn_note():
    # The churn note is gone (docs/MVP.md, Triage); the empty list stays.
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


def test_prompt_asks_for_route_reason_and_rewrite():
    prompt = build_prompt(TABLES)
    contract = prompt.split("# Output Contract")[1]
    for field in ("route:", "reason:", "rewritten_question:"):
        assert field in contract
    assert "# Rewriting the question" in prompt
    assert "Never name a table in the reason" in prompt


def test_prompt_rules():
    prompt = build_prompt(TABLES)
    assert "Don't read a word as something else to make a table fit" in prompt
    assert "Never use an assumption to make a table fit" in prompt
    rules = " ".join(prompt.split("# Rules")[1].split("# Rewriting")[0].split())
    assert "Never return a column name, or a view or table named inside" in rules
    # A count on a loaded table isn't refused for lack of a "signups" column.
    assert "counts, sums and averages of a table's rows and columns" in rules
    # Item 16 hand check: two tables that both fit were both listed, and the
    # question refused. The fewest tables, but a split still needs its table.
    assert "List the fewest tables that together hold everything" in rules
    assert "Add a table only for a column the others don't have" in rules
    assert "a measure split by a column of another table needs both" in rules
    assert "List every table" not in prompt


def test_prompt_has_the_missing_split_example():
    # Item 20: the measure exists but the split doesn't, so refuse. On another
    # topic than marketing, so question 5 still tests matching, not memory.
    examples = build_prompt(TABLES).split("# Examples")[1].split("# Output")[0]
    assert "Question: What was revenue by customer age group last month?" in examples
    assert "we don't record customers' age" in examples
    assert "marketing" not in examples.lower()
    assert 'missing: ["customer age group"]' in examples
    contract = build_prompt(TABLES).split("# Output Contract")[1]
    assert "- missing:" in contract


def test_prompt_lists_every_verified_metric_with_its_table():
    metrics = build_prompt(TABLES).split("<metrics>")[1].split("</metrics>")[0]
    for metric_id, metric in METRICS.items():
        assert f"- {metric_id} ({metric['table']}): " in metrics


def test_prompt_has_the_verified_examples_and_the_near_miss():
    examples = build_prompt(TABLES).split("# Examples")[1].split("# Output")[0]
    assert "metric: revenue_last_month\nroute: verified" in examples
    assert "metric: total_users\nroute: verified" in examples
    near_miss = examples.split("card payments last month?")[1].split("Question:")[0]
    assert "route: exploratory" in near_miss
    assert "metric:" not in near_miss


def test_examples_are_not_the_hand_checked_questions():
    # Q1 and the near misses in docs/MVP.md test matching, not memory.
    examples = load_prompt("system.md").split("# Examples")[1].lower()
    for question in (
        "how much revenue did we make last month?",
        "what was revenue by payment method last month?",
        "how many users do we have?",
    ):
        assert question not in examples


def test_metric_ids_in_the_examples_are_in_the_list():
    prompt = load_prompt("system.md")
    examples = prompt.split("# Examples")[1].split("# Output")[0]
    used = set(re.findall(r"metric: (\w+)", examples))
    assert used and used <= set(METRICS)


def test_prompt_files_have_only_their_placeholders():
    # str.format would fail on any other brace in the files.
    load_prompt("system.md").format(
        analysis_date="", last_month="", tables="", metrics="", notes=""
    )
    load_prompt("request.md").format(question="")


def test_prompt_has_the_analysis_date():
    prompt = build_prompt(TABLES)
    section = prompt.split("# Analysis date")[1].split("# Tables")[0]
    assert "2026-09-24" in section
    assert "Last month is August 2026." in section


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


def test_missing_prompt_file_fails_at_startup(monkeypatch, tmp_path):
    monkeypatch.setattr("ask_data_bot.triage.router.PROMPTS_DIR", tmp_path)
    with pytest.raises(FileNotFoundError):
        make_router(FakeLLM(reply()), TABLES)


# The checks, in code


def test_exploratory_on_one_loaded_table_passes():
    assert check(tables=["public.users"]) == ("exploratory", ["public.users"], "")


def test_the_same_table_twice_is_one_table():
    tables = ["public.payments", "public.payments"]
    assert check(tables=tables) == ("exploratory", ["public.payments"], "")


def test_refuse_keeps_the_reason_and_drops_the_tables():
    result = check(tables=["public.users"], route="refuse", reason=" No channels. ")
    assert result == ("refuse", [], "No channels.")


def test_refuse_without_tables_keeps_the_reason():
    assert check(reason="No tickets.") == ("refuse", [], "No tickets.")


def test_exploratory_without_tables_is_refused_without_a_reason():
    # The safer side wins, and the LLM's reason is only for refusals.
    result = check(route="exploratory", reason="Should not show.")
    assert result == ("refuse", [], "")


def test_exploratory_drops_a_reason():
    assert check(tables=["public.payments"], reason="x")[2] == ""


def test_answer_with_a_missing_part_is_refused_with_the_reason():
    # Item 20: question 5 was answered on users with device as a stand-in.
    result = check(
        tables=["public.users"],
        route="exploratory",
        missing=["marketing channel"],
        reason=" we don't record marketing channels. ",
    )
    assert result == ("refuse", [], "we don't record marketing channels.")


def test_answer_with_a_missing_part_and_no_reason_is_a_plain_refusal():
    result = check(tables=["public.users"], route="exploratory", missing=["x"])
    assert result == ("refuse", [], "")


def test_blank_missing_parts_are_ignored():
    result = check(tables=["public.users"], missing=["", "  "])
    assert result == ("exploratory", ["public.users"], "")


def test_a_placeholder_in_missing_is_still_a_gap():
    # A deliberate choice (item 20 review): no list of placeholder words in
    # code. The prompt asks for [] instead; a wrong refusal is the safer side.
    result = check(tables=["public.payments"], missing=["none"])
    assert result == ("refuse", [], "")


def test_missing_comes_first_in_the_reply():
    # The model writes the fields in order, so it names gaps before tables.
    assert list(RouterReply.model_fields)[0] == "missing"


def test_any_index_table_is_answered():
    # Item 16: the temporary rule for unloaded tables is gone.
    assert check(tables=["public.sessions"]) == (
        "exploratory",
        ["public.sessions"],
        "",
    )


def test_repeated_table_counts_once():
    names = ["public.trials", "public.trials"]
    assert check(tables=names) == ("exploratory", ["public.trials"], "")


@pytest.mark.parametrize(
    "tables",
    [
        ["public.payments", "public.users"],
        ["public.payments", "public.sessions", "public.users"],
    ],
)
def test_several_tables_are_answered_in_the_llms_order(tables):
    # Item 17: the temporary rule is gone; the Engine joins them.
    assert check(tables=tables) == ("exploratory", tables, "")


@pytest.mark.parametrize(
    "names, route",
    [
        (["payments"], "exploratory"),
        (["marts.user_revenue_summary"], "exploratory"),
        # Index tables outside v1, and a view the index names (item 16).
        (["marts.user_activity_metrics"], "exploratory"),
        (["ml.trial_snapshot"], "exploratory"),
        (["ml.trial_snapshot_latest"], "exploratory"),
        (["public.payments", "x"], "exploratory"),
    ],
)
def test_unknown_name_in_an_answer_raises(names, route):
    bad = RouterReply(**reply(tables=names, route=route))
    known = {table["table"] for table in load_tables()}
    with pytest.raises(UnknownTablesError) as error:
        check_route(bad, known)
    # The names go with the error, so the graph can log them.
    assert error.value.tables == [name for name in names if name not in known]


def test_refusal_with_an_unknown_name_is_still_a_refusal():
    # The safer side wins: the refusal and its reason go through.
    result = check(tables=["public.weather"], route="refuse", reason="no weather.")
    assert result == ("refuse", [], "no weather.")


def test_llm_route_outside_the_three_fails():
    with pytest.raises(ValueError):
        RouterReply(**reply(tables=["public.payments"], route="maybe"))


# The verified route, in code


def metric_of(**kwargs):
    """Run check_route, then check_metric, on a made-up reply."""
    llm_reply = RouterReply(**reply(**kwargs))
    route, tables, _ = check_route(llm_reply, KNOWN)
    assert route == "exploratory"
    return check_metric(llm_reply, tables)


@pytest.mark.parametrize("metric_id", sorted(METRICS))
def test_verified_with_a_listed_metric_on_its_table_passes(metric_id):
    table = METRICS[metric_id]["table"]
    assert metric_of(tables=[table], route="verified", metric=metric_id) == metric_id


def test_verified_metric_id_is_stripped():
    result = metric_of(
        tables=["public.users"], route="verified", metric=" total_users "
    )
    assert result == "total_users"


@pytest.mark.parametrize(
    "tables, metric",
    [
        (["public.payments"], "total_users"),
        (["public.users"], "revenue_last_month"),
        (["public.payments"], "revenue_by_method"),
        (["public.payments"], ""),
        (["public.payments"], "Revenue_Last_Month"),
    ],
)
def test_verified_that_fails_the_check_goes_exploratory(tables, metric):
    assert metric_of(tables=tables, route="verified", metric=metric) == ""


def test_a_metric_with_an_exploratory_route_is_ignored():
    result = metric_of(
        tables=["public.payments"], route="exploratory", metric="total_revenue"
    )
    assert result == ""


def test_verified_with_two_tables_goes_exploratory():
    # A stored metric runs on exactly its own table.
    result = metric_of(
        tables=["public.payments", "public.users"],
        route="verified",
        metric="total_revenue",
    )
    assert result == ""


def test_verified_with_a_missing_part_is_refused():
    result = check(
        tables=["public.payments"],
        route="verified",
        metric="revenue_last_month",
        missing=["region"],
        reason="no region on payments.",
    )
    assert result == ("refuse", [], "no region on payments.")


# The Router


def test_verified_hands_on_the_metric_and_its_fixed_reading():
    # The LLM's rewrite and readings are dropped: the stored query never
    # followed them (item 13 review: July read as last month).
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


def test_refusal_hands_on_only_the_reason():
    llm = FakeLLM(
        reply(
            assumptions=["Channel means marketing channel."],
            reason="We have no marketing channel data.",
            rewritten_question="Signups by marketing channel.",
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
        "llm_tables": [],
    }


def test_answer_with_a_missing_part_hands_on_only_the_reason():
    # Item 20: an exploratory reply with a gap leaks nothing to the Engine.
    llm = FakeLLM(
        reply(
            ["public.users"],
            ["Marketing channel means signup device."],
            route="exploratory",
            reason="we don't record marketing channels.",
            missing=["marketing channel"],
        )
    )
    decision = make_router(llm, TABLES)("Which marketing channel works best?")
    assert decision == {
        "route": "refuse",
        "tables": [],
        "rewritten_question": "",
        "assumptions": [],
        "reason": "we don't record marketing channels.",
        "metric": "",
        "llm_tables": ["public.users"],
    }


def test_code_refusal_hands_on_the_llm_tables_as_given():
    # Item 16 hand check: a refusal in code must be explainable from the log,
    # so the names the LLM gave go on.
    # The code refuses an answer with a missing part.
    names = ["public.trials", "public.users"]
    llm = FakeLLM(reply(names, missing=["marketing channel"]))
    decision = make_router(llm, load_tables())("Trial conversion by channel?")
    assert decision["route"] == "refuse"
    assert decision["tables"] == []
    assert decision["llm_tables"] == names


def test_unknown_name_from_the_llm_raises():
    llm = FakeLLM(reply(["public.weather"]))
    with pytest.raises(ValueError):
        make_router(llm, TABLES)("What was the weather?")


# The whole flow


def build_with_router(llm):
    """Build the graph with the real Router on a fake LLM."""
    return make_graph(make_router(llm, TABLES), fake_engine, fake_metrics, {CHANNEL})


def test_flow_answer_with_the_router():
    graph = build_with_router(FakeLLM(reply(["public.payments"])))
    text = answer(graph, make_event("<@U000BOT> How much revenue last month?"))
    assert text.startswith("🔍")
    assert "`public.payments`" in text


def test_flow_answers_a_table_that_was_refused_before_item_16():
    llm = FakeLLM(reply(["public.trials"]))
    router = make_router(llm, load_tables())
    graph = make_graph(router, fake_engine, fake_metrics, {CHANNEL})
    text = answer(graph, make_event("<@U000BOT> Trial conversion rate?"))
    assert text.startswith("🔍")
    assert "`public.trials`" in text


def test_flow_verified_with_the_router():
    llm = FakeLLM(reply(["public.users"], route="verified", metric="total_users"))
    text = answer(build_with_router(llm), make_event("<@U000BOT> How many users?"))
    assert text.startswith("✅")


def test_flow_failed_verified_check_goes_to_the_engine():
    llm = FakeLLM(reply(["public.payments"], route="verified", metric="total_users"))
    text = answer(build_with_router(llm), make_event("<@U000BOT> Revenue by method?"))
    assert text.startswith("🔍")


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


def test_flow_answers_on_several_tables():
    # Item 17: revenue by region names payments, subscriptions and users.
    names = ["public.payments", "public.subscriptions", "public.users"]
    graph = make_graph(
        make_router(FakeLLM(reply(names)), load_tables()),
        fake_engine,
        fake_metrics,
        {CHANNEL},
    )
    text = answer(graph, make_event("<@U000BOT> Revenue by region last month?"))
    assert text.startswith("🔍")
    assert "`public.payments`, `public.subscriptions`, `public.users`" in text


def test_flow_logs_the_llm_tables_of_a_code_refusal(caplog):
    llm = FakeLLM(reply(["public.trials", "public.users"], missing=["channel"]))
    graph = make_graph(
        make_router(llm, load_tables()), fake_engine, fake_metrics, {CHANNEL}
    )
    with caplog.at_level(logging.INFO, logger="ask_data_bot"):
        answer(graph, make_event("<@U000BOT> Trial conversion by channel?"))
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
