"""Smoke test of the whole flow: a fake Slack event, fake Triage and Engine.

Offline: no Slack, LLM or database calls. All IDs and numbers are made up.
"""

import logging

from ask_data_bot.graph import answer, make_graph, route_after_intake
from ask_data_bot.intake.guardrails import check_access_and_length
from ask_data_bot.intake.parser import parse_event

CHANNEL = "C000TEST"
USER = "U000TEST"
BOT = "U000BOT"


def make_event(text, channel=CHANNEL, user=USER):
    """Return a made-up Slack app_mention event."""
    return {
        "type": "app_mention",
        "user": user,
        "channel": channel,
        "text": text,
        "ts": "1000000000.000100",
    }


def fake_triage(question):
    """Answer payments questions, refuse the rest."""
    if "revenue" in question:
        return {
            "route": "answer",
            "view": "payments",
            "assumptions": ["Last month means August 2026."],
            "suggestion": "",
        }
    if "channel" in question:
        return {
            "route": "no_data",
            "view": "",
            "assumptions": [],
            "suggestion": "I can split signups by region or device instead.",
        }
    return {"route": "not_yet", "view": "", "assumptions": [], "suggestion": ""}


def fake_engine(question, view):
    """Return a fixed, made-up aggregate."""
    return {
        "ok": True,
        "result": "Revenue: $1,234.00",
        "query": "SELECT SUM(amount_usd) FROM payments",
        "assumptions": ["Revenue is cash collected."],
    }


def failing_engine(question, view):
    """Fail like a broken PandasAI call would."""
    raise RuntimeError("engine failed")


def build(engine_fn=fake_engine, allowed_users=frozenset()):
    """Build the graph with the fakes and the test channel."""
    return make_graph(fake_triage, engine_fn, {CHANNEL}, set(allowed_users))


def test_graph_edges():
    """The graph has the shape of the design: Intake → Triage → Engine → Output."""
    edges = {(edge.source, edge.target) for edge in build().get_graph().edges}
    assert edges == {
        ("__start__", "intake"),
        ("intake", "triage"),
        ("intake", "__end__"),
        ("triage", "engine"),
        ("triage", "__end__"),
        ("engine", "output"),
        ("output", "__end__"),
    }


def test_answer_path(caplog):
    """A payments question gets a 🔍 answer with the query, assumptions and ID."""
    with caplog.at_level(logging.INFO, logger="ask_data_bot"):
        reply = answer(build(), make_event(f"<@{BOT}> how much revenue last month?"))

    assert reply.startswith("🔍")
    assert "$1,234.00" in reply
    assert "SELECT SUM(amount_usd) FROM payments" in reply
    assert "Last month means August 2026." in reply
    assert "Revenue is cash collected." in reply
    assert "Question ID:" in reply
    steps = [record.getMessage() for record in caplog.records]
    for step in ("intake", "triage", "engine", "output"):
        assert any(f"step={step}" in message for message in steps)


def test_refusal_no_data():
    """A question about data we don't have gets refused, with the suggestion."""
    reply = answer(build(), make_event(f"<@{BOT}> which marketing channel works best?"))
    assert reply.startswith("We don't have that data.")
    assert "region or device" in reply


def test_refusal_not_yet():
    """A question about data not in v1 gets "not in the bot yet"."""
    reply = answer(build(), make_event(f"<@{BOT}> how many active users last month?"))
    assert reply.startswith("That data isn't in the bot yet.")


def test_engine_error_becomes_couldnt_answer():
    """An Engine failure gives an honest "couldn't answer", not a crash."""
    graph = build(engine_fn=failing_engine)
    reply = answer(graph, make_event(f"<@{BOT}> how much revenue last month?"))
    assert reply.startswith("🔍 I couldn't answer this.")
    assert "Question ID:" in reply


def test_blocked_empty_message():
    """A mention with no question gets a hint."""
    reply = answer(build(), make_event(f"<@{BOT}>"))
    assert reply.startswith("Ask me a question")


def test_blocked_too_long():
    """A very long message is blocked."""
    reply = answer(build(), make_event(f"<@{BOT}> " + "a" * 501))
    assert reply.startswith("That message is too long.")


def test_blocked_user_not_on_allowlist():
    """Someone not on the user allowlist is told they have no access."""
    graph = build(allowed_users={"U000OTHER"})
    reply = answer(graph, make_event(f"<@{BOT}> how much revenue last month?"))
    assert reply.startswith("Sorry, you don't have access")


def test_other_channel_gets_no_reply():
    """Outside the allowed channels the bot posts nothing at all."""
    event = make_event(f"<@{BOT}> how much revenue last month?", channel="C000OTHER")
    assert answer(build(), event) is None


def test_route_after_intake():
    """The routing function ends the run only when Intake blocked."""
    assert route_after_intake({"blocked_reason": "empty"}) == "end"
    assert route_after_intake({"blocked_reason": None}) == "triage"


def make_triage(decision):
    """Return a fake Triage that always gives the same decision."""
    return lambda question: decision


def failing_triage(question):
    """Fail like a timed-out LLM call would."""
    raise TimeoutError("llm timed out")


def test_triage_error_becomes_couldnt_answer(caplog):
    """A Triage failure still gives a reply and a logged outcome."""
    graph = make_graph(failing_triage, fake_engine, {CHANNEL}, set())
    with caplog.at_level(logging.INFO, logger="ask_data_bot"):
        reply = answer(graph, make_event(f"<@{BOT}> how much revenue last month?"))
    assert reply.startswith("🔍 I couldn't answer this.")
    assert any("step=triage decision=error" in r.getMessage() for r in caplog.records)


def test_unknown_triage_route_becomes_couldnt_answer():
    """A route v1 doesn't know, like clarify, doesn't crash the run."""
    decision = {"route": "clarify", "view": "", "assumptions": [], "suggestion": ""}
    graph = make_graph(make_triage(decision), fake_engine, {CHANNEL}, set())
    reply = answer(graph, make_event(f"<@{BOT}> how did it go?"))
    assert reply.startswith("🔍 I couldn't answer this.")


def test_answer_without_view_becomes_couldnt_answer():
    """An answer with no view never reaches the Engine."""
    decision = {"route": "answer", "view": "", "assumptions": [], "suggestion": ""}
    calls = []

    def engine(question, view):
        calls.append(view)
        return fake_engine(question, view)

    graph = make_graph(make_triage(decision), engine, {CHANNEL}, set())
    reply = answer(graph, make_event(f"<@{BOT}> how much revenue?"))
    assert reply.startswith("🔍 I couldn't answer this.")
    assert calls == []


def test_bad_engine_result_becomes_couldnt_answer():
    """An Engine result with the wrong shape doesn't crash the run."""
    graph = build(engine_fn=lambda question, view: None)
    reply = answer(graph, make_event(f"<@{BOT}> how much revenue last month?"))
    assert reply.startswith("🔍 I couldn't answer this.")


def test_answer_is_escaped_for_slack():
    """SQL with < and a mention in the data can't turn into Slack markup."""

    def engine(question, view):
        return {
            "ok": True,
            "result": "Top value: <!channel>",
            "query": "SELECT 1 FROM payments WHERE payment_date < DATE '2026-09-01'",
            "assumptions": [],
        }

    reply = answer(build(engine_fn=engine), make_event(f"<@{BOT}> revenue?"))
    assert "&lt;!channel&gt;" in reply
    assert "payment_date &lt; DATE '2026-09-01'" in reply
    assert "<!channel>" not in reply


def test_query_with_backticks_and_empty_query():
    """Backticks can't close the code block; an empty query says so."""

    def engine(question, view):
        return {"ok": True, "result": "1", "query": "", "assumptions": []}

    reply = answer(build(engine_fn=engine), make_event(f"<@{BOT}> revenue?"))
    assert "(no query)" in reply
    assert "``````" not in reply


def test_only_the_leading_mention_is_removed():
    """A mention inside the question stays; the bot's own mention goes."""
    event = make_event(f"<@{BOT}|ask-data-bot> how much did <@U000KIM> pay?")
    assert parse_event(event)["question"] == "how much did <@U000KIM> pay?"


def test_question_length_limit():
    """Exactly 500 characters is allowed, 501 is blocked."""
    assert check_access_and_length("a" * 500, USER, CHANNEL, {CHANNEL}, set()) is None
    too_long = check_access_and_length("a" * 501, USER, CHANNEL, {CHANNEL}, set())
    assert too_long == "too_long"
