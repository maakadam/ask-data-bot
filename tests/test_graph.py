"""Smoke test of the whole flow: a fake Slack event, fake Triage and lanes.

Offline: no Slack, LLM or database calls. All IDs and numbers are made up.
"""

import logging

import pandas as pd
import pytest

from ask_data_bot.graph import answer, make_graph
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


def refusal(reason=""):
    """Return a made-up Triage refusal."""
    return {
        "route": "refuse",
        "tables": [],
        "rewritten_question": "",
        "assumptions": [],
        "reason": reason,
        "metric": "",
    }


def fake_triage(question):
    """Answer revenue questions, refuse the rest."""
    if "revenue" in question:
        return {
            "route": "exploratory",
            "tables": ["public.payments"],
            "rewritten_question": "Total revenue in August 2026.",
            "assumptions": ["Revenue means payments, before refunds."],
            "reason": "",
            "metric": "",
        }
    if "users" in question:
        return {
            "route": "verified",
            "tables": ["public.users"],
            "rewritten_question": "Number of user accounts, all time.",
            "assumptions": [],
            "reason": "",
            "metric": "total_users",
        }
    return refusal()


def fake_engine(question, tables, assumptions):
    """Return a fixed, made-up aggregate."""
    return {
        "ok": True,
        "label": "🔍",
        "result": "Revenue: $1,234.00",
        "query": "SELECT SUM(amount_usd) FROM payments",
        "tables": tables,
        "assumptions": ["Revenue is cash collected."],
    }


def failing_engine(question, tables, assumptions):
    """Fail like a broken PandasAI call would."""
    raise RuntimeError("engine failed")


def fake_metrics(metric_id):
    """Return a made-up stored metric, as a one-cell table."""
    return {
        "ok": True,
        "label": "✅",
        "result": pd.DataFrame({"users": [12345]}),
        "query": "SELECT COUNT(DISTINCT user_id) AS users\nFROM public.users",
        "tables": ["public.users"],
        "assumptions": [],
    }


def build(engine_fn=fake_engine, metrics_fn=fake_metrics):
    """Build the graph with the fakes and the test channel."""
    return make_graph(fake_triage, engine_fn, metrics_fn, {CHANNEL})


def test_graph_edges():
    """The graph has the shape of the design: Intake → Triage → lane → Output."""
    edges = {(edge.source, edge.target) for edge in build().get_graph().edges}
    assert edges == {
        ("__start__", "intake"),
        ("intake", "triage"),
        ("intake", "__end__"),
        ("triage", "engine"),
        ("triage", "metrics"),
        ("triage", "__end__"),
        ("engine", "output"),
        ("metrics", "output"),
        ("output", "__end__"),
    }


def test_answer_path(caplog):
    """A payments question gets the 🔍 template, and the query as a second message."""
    with caplog.at_level(logging.INFO, logger="ask_data_bot"):
        state = build().invoke(
            {"event": make_event(f"<@{BOT}> how much revenue last month?")}
        )

    lines = state["reply"].splitlines()
    assert lines[:6] == [
        "🔍 *Check before sharing:* the AI wrote this query from your question.",
        "I read this as: Total revenue in August 2026.",
        "",
        "Revenue: $1,234.00",
        "",
        "*Based on:* `public.payments`",
    ]
    assert lines[6:9] == [
        "*Assumptions:*",
        "• Revenue means payments, before refunds.",
        "• Revenue is cash collected.",
    ]
    assert lines[9].startswith("_Data up to 2026-09-24 · Question ID: ")
    assert len(lines) == 10
    assert "SELECT" not in state["reply"]
    assert state["query_reply"] == (
        "*Query:*\n```SELECT SUM(amount_usd) FROM payments```"
    )
    steps = [record.getMessage() for record in caplog.records]
    for step in ("intake", "triage", "engine", "output"):
        assert any(f"step={step}" in message for message in steps)


def test_triage_log_has_the_llm_tables_only_for_a_refusal(caplog):
    """A refusal logs the LLM's tables ("-" if Triage gave none); an answer doesn't."""

    def triage(question):
        if "revenue" in question:
            return {**fake_triage(question), "llm_tables": ["public.payments"]}
        return {**refusal(), "llm_tables": ["public.trials", "public.users"]}

    graph = make_graph(triage, fake_engine, fake_metrics, {CHANNEL})
    with caplog.at_level(logging.INFO, logger="ask_data_bot"):
        answer(graph, make_event(f"<@{BOT}> trial conversion by country?"))
        answer(graph, make_event(f"<@{BOT}> how much revenue last month?"))
        # The graph's own fake gives no llm_tables at all.
        answer(build(), make_event(f"<@{BOT}> what's the weather?"))
    lines = [r.getMessage() for r in caplog.records if "step=triage" in r.getMessage()]
    assert lines[0].endswith(
        "decision=refuse tables=- metric=- "
        "llm_tables=public.trials,public.users"
    )
    assert "decision=exploratory" in lines[1]
    assert "llm_tables" not in lines[1]
    assert lines[2].endswith("decision=refuse tables=- metric=- llm_tables=-")


def test_triage_log_never_has_the_llms_free_text(caplog):
    """Only schema.table names reach the log; anything else becomes "?"."""

    def triage(question):
        # Made-up: the LLM put part of the question in its table list.
        return {**refusal(), "llm_tables": ["someone@example.invalid\nx", "ml.t"]}

    graph = make_graph(triage, fake_engine, fake_metrics, {CHANNEL})
    with caplog.at_level(logging.INFO, logger="ask_data_bot"):
        answer(graph, make_event(f"<@{BOT}> refunds for someone@example.invalid?"))
    line = next(r.getMessage() for r in caplog.records if "step=triage" in r.getMessage())
    assert line.endswith("llm_tables=?,ml.t")
    assert "example.invalid" not in caplog.text


def test_triage_error_logs_the_unknown_tables(caplog):
    """A table outside the v1 tables ends in couldn't-answer, logged with its name."""

    class UnknownTables(ValueError):
        tables = ["marts.user_activity_metrics", "not a name"]

    def triage(question):
        raise UnknownTables("outside the v1 tables")

    graph = make_graph(triage, fake_engine, fake_metrics, {CHANNEL})
    with caplog.at_level(logging.INFO, logger="ask_data_bot"):
        text = answer(graph, make_event(f"<@{BOT}> DAU last month?"))
    assert "couldn't" in text.lower()
    line = next(r.getMessage() for r in caplog.records if "step=triage" in r.getMessage())
    assert line.endswith(
        "decision=error error=UnknownTables llm_tables=marts.user_activity_metrics,?"
    )


def test_verified_path(caplog):
    """A verified question gets the ✅ template from Metrics, not the Engine."""
    engine_calls, metric_calls = [], []

    def engine(question, tables, assumptions):
        engine_calls.append(question)
        return fake_engine(question, tables, assumptions)

    def metrics(metric_id):
        metric_calls.append(metric_id)
        return fake_metrics(metric_id)

    with caplog.at_level(logging.INFO, logger="ask_data_bot"):
        state = build(engine_fn=engine, metrics_fn=metrics).invoke(
            {"event": make_event(f"<@{BOT}> how many users do we have?")}
        )

    lines = state["reply"].splitlines()
    assert lines[:6] == [
        "✅ *Verified:* from a checked, stored query.",
        "I read this as: Number of user accounts, all time.",
        "",
        "users: 12,345",
        "",
        "*Based on:* `public.users`",
    ]
    assert lines[6].startswith("_Data up to 2026-09-24 · Question ID: ")
    assert len(lines) == 7
    assert state["query_reply"] == (
        "*Query:*\n```SELECT COUNT(DISTINCT user_id) AS users\nFROM public.users```"
    )
    assert metric_calls == ["total_users"]
    assert engine_calls == []
    steps = [record.getMessage() for record in caplog.records]
    assert any("step=metrics decision=ok metric=total_users" in m for m in steps)


def failing_triage(question):
    """Fail like a timed-out LLM call would."""
    raise TimeoutError("llm timed out")


def failing_metrics(metric_id):
    """Fail like a database outage would."""
    raise RuntimeError("database down")


@pytest.mark.parametrize(
    "triage_fn, engine_fn, metrics_fn, question, log",
    [
        (failing_triage, fake_engine, fake_metrics, "how much revenue?", "triage"),
        (fake_triage, failing_engine, fake_metrics, "how much revenue?", "engine"),
        (fake_triage, fake_engine, failing_metrics, "how many users?", "metrics"),
        # A lane result with the wrong shape doesn't crash the run.
        (fake_triage, lambda *args: None, fake_metrics, "how much revenue?", None),
    ],
)
def test_failure_becomes_couldnt_answer(
    caplog, triage_fn, engine_fn, metrics_fn, question, log
):
    """A failing step still gives a reply, no query message and a logged outcome."""
    graph = make_graph(triage_fn, engine_fn, metrics_fn, {CHANNEL})
    with caplog.at_level(logging.INFO, logger="ask_data_bot"):
        state = graph.invoke({"event": make_event(f"<@{BOT}> {question}")})
    assert state["reply"].startswith("I couldn't answer this.")
    assert "Question ID:" in state["reply"]
    assert state.get("query_reply") is None
    if log:
        assert f"step={log} decision=error" in caplog.text


def test_engine_no_answer_logs_why(caplog):
    """The Engine's log details reach its line: why, tries, errors; never the query."""

    def giving_up_engine(question, tables, assumptions):
        log = {"tries": 3, "errors": "join,join,join", "why": "error_response"}
        return {**fake_engine(question, tables, assumptions), "ok": False, "log": log}

    with caplog.at_level(logging.INFO, logger="ask_data_bot"):
        build(engine_fn=giving_up_engine).invoke(
            {"event": make_event(f"<@{BOT}> how much revenue last month?")}
        )

    line = next(r.getMessage() for r in caplog.records if "step=engine" in r.getMessage())
    assert line.endswith(
        "decision=no_answer tries=3 errors=join,join,join why=error_response"
    )
    assert "SELECT" not in caplog.text


def test_empty_period_says_no_data_and_shows_the_query():
    """An empty result is an answer: "No data for that period." and its query."""

    def empty_engine(question, tables, assumptions):
        table = pd.DataFrame({"method": [], "revenue_usd": []})
        return {**fake_engine(question, tables, assumptions), "result": table}

    event = make_event(f"<@{BOT}> how much revenue last month?")
    state = build(engine_fn=empty_engine).invoke({"event": event})

    assert state["reply"].splitlines()[3] == "No data for that period."
    assert state["query_reply"] is not None


@pytest.mark.parametrize(
    "reason, reply",
    [
        ("No channel data.", "We don't have that data: No channel data."),
        ("", "We don't have that data."),
        # LLM text in a refusal can't turn into Slack markup.
        ("No <!channel> data.", "We don't have that data: No &lt;!channel&gt; data."),
    ],
)
def test_refusal(reason, reply):
    """A refusal shows Triage's reason, or the fixed sentence, and no query."""
    graph = make_graph(lambda q: refusal(reason), fake_engine, fake_metrics, {CHANNEL})
    state = graph.invoke({"event": make_event(f"<@{BOT}> which channel works best?")})
    assert state["reply"] == reply
    assert state.get("query_reply") is None


def test_engine_gets_the_handoff():
    """The Engine gets the rewritten question, the tables and the assumptions."""
    calls = []

    def engine(question, tables, assumptions):
        calls.append((question, tables, assumptions))
        return fake_engine(question, tables, assumptions)

    answer(
        build(engine_fn=engine), make_event(f"<@{BOT}> how much revenue last month?")
    )
    assert calls == [
        (
            "Total revenue in August 2026.",
            ["public.payments"],
            ["Revenue means payments, before refunds."],
        )
    ]


def test_lane_tables_replace_triage_tables():
    """The answer shows the tables the lane's query used, not Triage's pick."""

    def engine(question, tables, assumptions):
        return {**fake_engine(question, tables, assumptions), "tables": ["public.x"]}

    reply = answer(
        build(engine_fn=engine), make_event(f"<@{BOT}> how much revenue last month?")
    )
    assert "*Based on:* `public.x`" in reply
    assert "public.payments" not in reply


@pytest.mark.parametrize(
    "text, reply",
    [
        (f"<@{BOT}>", "Ask me a question"),
        (f"<@{BOT}> " + "a" * 501, "That message is too long."),
    ],
)
def test_blocked_message_gets_a_hint(text, reply):
    """A mention with no question, or a very long one, is blocked with a hint."""
    assert answer(build(), make_event(text)).startswith(reply)


def test_anyone_in_the_channel_may_ask():
    """There is no per-user allowlist: any user in the channel gets an answer."""
    event = make_event(f"<@{BOT}> how much revenue last month?", user="U000OTHER")
    assert answer(build(), event).startswith("🔍")


def test_other_channel_gets_no_reply():
    """Outside the allowed channels the bot posts nothing at all."""
    event = make_event(f"<@{BOT}> how much revenue last month?", channel="C000OTHER")
    assert answer(build(), event) is None


def test_answer_is_escaped_for_slack():
    """SQL with < and a mention in the data can't turn into Slack markup."""

    def engine(question, tables, assumptions):
        return {
            "ok": True,
            "label": "🔍",
            "result": "Top value: <!channel>",
            "query": "SELECT 1 FROM payments WHERE payment_date < DATE '2026-09-01'",
            "tables": tables,
            "assumptions": [],
        }

    state = build(engine_fn=engine).invoke({"event": make_event(f"<@{BOT}> revenue?")})
    assert "&lt;!channel&gt;" in state["reply"]
    assert "<!channel>" not in state["reply"]
    assert "payment_date &lt; DATE '2026-09-01'" in state["query_reply"]


def test_only_the_leading_mention_is_removed():
    """A mention inside the question stays; the bot's own mention goes."""
    event = make_event(f"<@{BOT}|ask-data-bot> how much did <@U000KIM> pay?")
    assert parse_event(event)["question"] == "how much did <@U000KIM> pay?"


def test_question_length_limit():
    """Exactly 500 characters is allowed, 501 is blocked."""
    assert check_access_and_length("a" * 500, CHANNEL, {CHANNEL}) is None
    assert check_access_and_length("a" * 501, CHANNEL, {CHANNEL}) == "too_long"
