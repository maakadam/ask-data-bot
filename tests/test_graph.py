"""Smoke test of the whole flow: a fake Slack event, fake Triage and Engine.

Offline: no Slack, LLM or database calls. All IDs and numbers are made up.
"""

import logging

from ask_data_bot.graph import answer, make_graph, route_after_intake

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
