"""The Router and the knowledge index, with a fake LLM.

Offline: no LLM calls. The questions are the made-up test questions.
"""

import pytest

from ask_data_bot.graph import answer, make_graph
from ask_data_bot.triage.index import (
    V1_NOTES,
    V1_VIEWS,
    describe_tables,
    load_index,
)
from ask_data_bot.triage.router import RouterReply, build_prompt, make_router
from tests.test_graph import CHANNEL, fake_engine, make_event

TABLES = [
    {"table": "public.payments", "description": "Revenue."},
    {"table": "public.users", "description": "Signups."},
    {"table": "public.sessions", "description": "Active users."},
    {"table": "public.trials", "description": "Trial conversion."},
]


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


def reply(route, view="", assumptions=(), suggestion=""):
    """Return a made-up LLM reply."""
    return {
        "route": route,
        "view": view,
        "assumptions": list(assumptions),
        "suggestion": suggestion,
    }


def test_index_has_the_v1_views_and_the_not_yet_tables():
    names = {table["table"] for table in load_index()}
    assert set(V1_VIEWS) <= names
    assert {"public.sessions", "public.trials"} <= names


def test_index_without_a_v1_view_fails(tmp_path):
    path = tmp_path / "index.yaml"
    path.write_text("tables:\n- table: public.payments\n  description: x\n")
    with pytest.raises(ValueError):
        load_index(path)


def test_describe_tables_splits_in_and_out_of_v1():
    in_bot = describe_tables(TABLES, in_bot=True)
    not_yet = describe_tables(TABLES, in_bot=False)
    assert "public.payments: Revenue." in in_bot
    assert "public.users" in in_bot
    assert "public.sessions" not in in_bot
    assert "public.sessions: Active users." in not_yet
    assert "public.trials" in not_yet
    assert "public.payments" not in not_yet


def test_prompt_is_built_from_the_real_index():
    prompt = build_prompt(load_index())
    in_bot, rest = prompt.split("Tables we have that are not in the bot yet:")
    not_yet = rest.split("Notes on what the bot can't answer yet:")[0]
    assert "public.payments" in in_bot and "public.users" in in_bot
    for table in (
        "public.sessions",
        "public.trials",
        "public.subscriptions",
        "ml.churn_snapshot",
        "ml.trial_snapshot",
        "marts.user_activity_metrics",
    ):
        assert table in not_yet
    # The excluded table is never offered.
    assert "marts.user_revenue_summary" not in prompt


def test_prompt_says_splits_across_tables_are_not_yet():
    prompt = build_prompt(TABLES)
    assert "revenue by country" in prompt


def test_prompt_has_the_v1_notes():
    prompt = build_prompt(TABLES)
    for note in V1_NOTES:
        assert f"- {note}" in prompt
    assert any("Churn" in note for note in V1_NOTES)


def test_answer():
    llm = FakeLLM(reply("answer", "public.payments", ["Revenue means payments."]))
    decision = make_router(llm, TABLES)("How much revenue did we make last month?")
    assert decision == {
        "route": "answer",
        "view": "public.payments",
        "assumptions": ["Revenue means payments."],
        "suggestion": "",
    }
    assert llm.schema is RouterReply


def test_not_yet_drops_the_view():
    llm = FakeLLM(reply("not_yet", "public.users"))
    decision = make_router(llm, TABLES)("How many active users did we have?")
    assert decision["route"] == "not_yet"
    assert decision["view"] == ""


def test_no_data_keeps_the_suggestion():
    llm = FakeLLM(reply("no_data", suggestion="I can split signups by device."))
    decision = make_router(llm, TABLES)("Which marketing channel brings most signups?")
    assert decision["route"] == "no_data"
    assert decision["suggestion"] == "I can split signups by device."


def test_question_goes_in_the_user_message_not_the_prompt():
    llm = FakeLLM(reply("no_data"))
    make_router(llm, TABLES)("Which marketing channel?")
    (system_role, system_text), (user_role, user_text) = llm.messages
    assert (system_role, user_role) == ("system", "human")
    assert "Which marketing channel?" not in system_text
    assert user_text == "Which marketing channel?"


@pytest.mark.parametrize("view", ["public.sessions", "payments", ""])
def test_answer_outside_v1_raises(view):
    llm = FakeLLM(reply("answer", view))
    with pytest.raises(ValueError):
        make_router(llm, TABLES)("How many active users did we have?")


def test_unknown_route_from_the_llm_raises():
    llm = FakeLLM(reply("clarify"))
    with pytest.raises(ValueError):
        make_router(llm, TABLES)("What about it?")


def build_with_router(llm):
    """Build the graph with the real Router on a fake LLM."""
    return make_graph(make_router(llm, TABLES), fake_engine, {CHANNEL}, set())


def test_flow_answer_with_the_router():
    graph = build_with_router(FakeLLM(reply("answer", "public.payments")))
    text = answer(graph, make_event("<@U000BOT> How much revenue last month?"))
    assert text.startswith("🔍")
    assert "`public.payments`" in text


def test_flow_refusals_with_the_router():
    graph = build_with_router(FakeLLM(reply("not_yet")))
    text = answer(graph, make_event("<@U000BOT> How many active users?"))
    assert text.startswith("That data isn't in the bot yet.")
    graph = build_with_router(FakeLLM(reply("no_data", suggestion="Try devices.")))
    text = answer(graph, make_event("<@U000BOT> Which marketing channel?"))
    assert text == "We don't have that data. Try devices."


@pytest.mark.parametrize(
    "bad_reply",
    [RuntimeError("LLM down"), reply("answer", "public.sessions")],
)
def test_flow_bad_llm_reply_becomes_couldnt_answer(bad_reply):
    graph = build_with_router(FakeLLM(bad_reply))
    text = answer(graph, make_event("<@U000BOT> How many active users?"))
    assert text.startswith("🔍 I couldn't answer this.")
