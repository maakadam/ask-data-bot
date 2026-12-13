"""The Router and the knowledge index, with a fake LLM.

Offline: no LLM calls. The questions are the made-up test questions.
"""

import re

import pytest

from ask_data_bot.graph import answer, make_graph
from ask_data_bot.triage.index import (
    V1_NOTES,
    V1_SUGGESTION,
    V1_VIEWS,
    describe_tables,
    load_index,
)
from ask_data_bot.triage.router import (
    RouterReply,
    build_prompt,
    decide_route,
    load_prompt,
    make_router,
)
from tests.test_graph import CHANNEL, fake_engine, make_event

TABLES = [
    {"table": "public.payments", "description": "Revenue."},
    {"table": "public.users", "description": "Signups."},
    {"table": "public.sessions", "description": "Active users."},
    {"table": "public.trials", "description": "Trial conversion."},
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


def reply(tables=(), assumptions=()):
    """Return a made-up LLM reply."""
    return {"tables": list(tables), "assumptions": list(assumptions)}


# The knowledge index


def test_index_has_the_v1_views_and_the_not_yet_tables():
    names = {table["table"] for table in load_index()}
    assert set(V1_VIEWS) <= names
    assert {"public.sessions", "public.trials"} <= names


def test_index_without_a_v1_view_fails(tmp_path):
    path = tmp_path / "index.yaml"
    path.write_text("tables:\n- table: public.payments\n  description: x\n")
    with pytest.raises(ValueError):
        load_index(path)


def test_describe_tables_lists_every_table():
    text = describe_tables(TABLES)
    assert "- public.payments: Revenue." in text
    assert "- public.sessions: Active users." in text
    assert len(text.splitlines()) == len(TABLES)


def test_table_names_in_the_examples_and_notes_are_in_the_index():
    # Catches a table renamed or dropped when the index is re-copied.
    names = {table["table"] for table in load_index()}
    examples = load_prompt("system.md").split("# Examples")[1]
    used = set(TABLE_NAME.findall(examples))
    for note in V1_NOTES:
        used |= set(TABLE_NAME.findall(note))
    assert used, "no table names found: the test would check nothing"
    assert used <= names


# The prompts


def test_prompt_lists_every_index_table_in_one_list():
    prompt = build_prompt(load_index())
    tables = prompt.split("<tables>")[1].split("</tables>")[0]
    for table in (
        "public.payments",
        "public.users",
        "public.sessions",
        "public.trials",
        "public.subscriptions",
        "ml.churn_snapshot",
        "ml.trial_snapshot",
        "marts.user_activity_metrics",
    ):
        assert f"- {table}:" in tables
    # No split into "in the bot" and "not yet": the LLM only matches.
    assert "not in the bot yet" not in prompt.lower()
    # The excluded table is never offered.
    assert "marts.user_revenue_summary" not in prompt


def test_prompt_never_says_what_v1_answers():
    prompt = build_prompt(TABLES)
    contract = prompt.split("# Output Contract")[1]
    assert not TABLE_NAME.search(contract)
    assert "suggestion" not in contract
    assert V1_SUGGESTION not in prompt


def test_prompt_has_the_notes():
    prompt = build_prompt(TABLES)
    notes = prompt.split("<notes>")[1].split("</notes>")[0]
    for note in V1_NOTES:
        assert f"- {note}" in notes
    assert any("Churn" in note for note in V1_NOTES)
    # Every placeholder was filled.
    assert "{" not in prompt and "}" not in prompt


def test_prompt_rules():
    prompt = build_prompt(TABLES)
    assert "Don't read a word as something else to make a table fit" in prompt
    assert "Never use an assumption to make a table fit" in prompt
    assert "Never return a view or table named inside a description" in prompt


def test_prompt_files_have_only_their_placeholders():
    # str.format would fail on any other brace in the files.
    load_prompt("system.md").format(
        analysis_date="", last_month="", tables="", notes=""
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


# The routing rules, in code


def test_no_tables_is_no_data():
    assert decide_route([], KNOWN) == ("no_data", "")


def test_one_v1_table_is_an_answer_on_that_view():
    assert decide_route(["public.users"], KNOWN) == ("answer", "public.users")


def test_one_table_outside_v1_is_not_yet():
    assert decide_route(["public.sessions"], KNOWN) == ("not_yet", "")


@pytest.mark.parametrize(
    "names",
    [
        ["public.payments", "public.users"],
        ["public.payments", "public.sessions"],
    ],
)
def test_two_tables_are_not_yet(names):
    assert decide_route(names, KNOWN) == ("not_yet", "")


def test_the_same_v1_table_twice_is_one_table():
    names = ["public.payments", "public.payments"]
    assert decide_route(names, KNOWN) == ("answer", "public.payments")


@pytest.mark.parametrize(
    "names",
    [
        ["payments"],
        ["marts.user_revenue_summary"],
        ["ml.trial_snapshot_latest"],
        ["public.payments", "x"],
    ],
)
def test_unknown_name_raises(names):
    known = {table["table"] for table in load_index()}
    with pytest.raises(ValueError):
        decide_route(names, known)


# The Router


def test_answer_has_no_suggestion():
    llm = FakeLLM(reply(["public.payments"], ["Revenue means payments."]))
    decision = make_router(llm, TABLES)("How much revenue did we make last month?")
    assert decision == {
        "route": "answer",
        "view": "public.payments",
        "assumptions": ["Revenue means payments."],
        "suggestion": "",
    }
    assert llm.schema is RouterReply


@pytest.mark.parametrize(
    "tables, route",
    [(["public.sessions"], "not_yet"), ([], "no_data")],
)
def test_refusals_get_the_fixed_suggestion(tables, route):
    llm = FakeLLM(reply(tables))
    decision = make_router(llm, TABLES)("How many active users did we have?")
    assert decision == {
        "route": route,
        "view": "",
        "assumptions": [],
        "suggestion": V1_SUGGESTION,
    }


def test_suggestion_names_no_table():
    assert not TABLE_NAME.search(V1_SUGGESTION)


def test_unknown_name_from_the_llm_raises():
    llm = FakeLLM(reply(["public.weather"]))
    with pytest.raises(ValueError):
        make_router(llm, TABLES)("What was the weather?")


# The whole flow


def build_with_router(llm):
    """Build the graph with the real Router on a fake LLM."""
    return make_graph(make_router(llm, TABLES), fake_engine, {CHANNEL})


def test_flow_answer_with_the_router():
    graph = build_with_router(FakeLLM(reply(["public.payments"])))
    text = answer(graph, make_event("<@U000BOT> How much revenue last month?"))
    assert text.startswith("🔍")
    assert "`public.payments`" in text


def test_flow_refusals_with_the_router():
    graph = build_with_router(FakeLLM(reply(["public.sessions"])))
    text = answer(graph, make_event("<@U000BOT> How many active users?"))
    assert text.startswith("That data isn't in the bot yet.")
    graph = build_with_router(FakeLLM(reply()))
    text = answer(graph, make_event("<@U000BOT> Which marketing channel?"))
    assert text == f"We don't have that data. {V1_SUGGESTION}"


@pytest.mark.parametrize(
    "bad_reply",
    [RuntimeError("LLM down"), reply(["public.weather"])],
)
def test_flow_bad_llm_reply_becomes_couldnt_answer(bad_reply):
    graph = build_with_router(FakeLLM(bad_reply))
    text = answer(graph, make_event("<@U000BOT> How many active users?"))
    assert text.startswith("🔍 I couldn't answer this.")
