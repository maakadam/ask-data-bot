"""The bot's flow as a LangGraph graph: Intake → Triage → Engine or Metrics → Output.

One graph run per Slack mention. There is no checkpointer: the Slack thread is
the only memory, so a reply in the thread is a new run.
"""

import re
import uuid
from typing import Callable, TypedDict

import pandas as pd
from langgraph.graph import END, StateGraph

from ask_data_bot.intake.guardrails import check_access_and_length
from ask_data_bot.intake.parser import parse_event
from ask_data_bot.log import log_step
from ask_data_bot.output.formatter import (
    format_answer,
    format_blocked,
    format_couldnt_answer,
    format_query,
    format_refusal,
)


class TriageDecision(TypedDict):
    """What Triage hands on about a question (docs/MVP.md, Triage).

    ``route`` is ``"exploratory"``, ``"verified"`` or ``"refuse"``. ``tables``
    are the checked table names, empty for a refusal. ``rewritten_question``
    is the question restated (given to the Engine, only shown for verified),
    empty for a refusal. ``reason`` is why it was refused, and may be empty.
    ``metric`` is the checked metric ID for verified, empty otherwise.
    ``llm_tables`` are the table names the LLM gave, before any check; the
    log shows them for a refusal, so it can be explained.
    """

    route: str
    tables: list[str]
    rewritten_question: str
    assumptions: list[str]
    reason: str
    metric: str
    llm_tables: list[str]


class EngineResult(TypedDict):
    """What a lane returned for a question (docs/MVP.md, Output).

    Both lanes return these fields, so Output doesn't need to know which one
    ran. ``ok`` is False when the lane couldn't answer. ``label`` is ``"🔍"``
    or ``"✅"``, set by the lane. ``result`` is the raw answer: a number, text
    or a table (a one-cell table is a number with its name); Output turns it
    into text. ``tables`` are the tables the query used.
    """

    ok: bool
    label: str
    result: int | float | str | pd.DataFrame
    query: str
    tables: list[str]
    assumptions: list[str]


# The routes Triage may return. Anything else is treated as a Triage error.
TRIAGE_ROUTES = ("exploratory", "verified", "refuse")

TriageFn = Callable[[str], TriageDecision]
# Takes the rewritten question, the tables and Triage's assumptions.
EngineFn = Callable[[str, list[str], list[str]], EngineResult]
# Takes the metric ID: no question text reaches the stored query.
MetricsFn = Callable[[str], EngineResult]


class BotState(TypedDict, total=False):
    """State shared by all nodes. Each node fills in its own keys."""

    event: dict
    question_id: str
    question: str
    channel_id: str
    thread_ts: str
    blocked_reason: str | None
    route: str
    tables: list[str]
    rewritten_question: str
    assumptions: list[str]
    metric: str
    engine_ok: bool
    label: str
    result: int | float | str | pd.DataFrame
    query: str
    reply: str | None
    query_reply: str | None


def route_after_intake(state: BotState) -> str:
    """End the run if Intake blocked the message, otherwise go to Triage."""
    if state.get("blocked_reason"):
        return "end"
    return "triage"


def route_after_triage(state: BotState) -> str:
    """Go to the Engine or Metrics for an answer, otherwise end with the refusal."""
    if state.get("route") == "exploratory":
        return "engine"
    if state.get("route") == "verified":
        return "metrics"
    return "end"


def lane_update(state: BotState, outcome: EngineResult) -> dict:
    """Turn a lane's result into state keys, the same for both lanes.

    Parameters
    ----------
    state : BotState
        The state so far, for Triage's assumptions.
    outcome : EngineResult
        What the Engine or Metrics returned.

    Returns
    -------
    dict
        The state keys Output reads.
    """
    return {
        "engine_ok": bool(outcome["ok"]),
        "label": str(outcome["label"]),
        # Raw: Output formats it (a number or a table, not only text).
        "result": outcome["result"],
        "query": str(outcome["query"]),
        # The tables the query used, from the lane, replace Triage's.
        "tables": list(outcome["tables"]),
        "assumptions": state.get("assumptions", []) + list(outcome["assumptions"]),
    }


# A table name as the LLM should write it: schema.table, nothing else.
TABLE_NAME = re.compile(r"[a-z_]+\.[a-z_]+")


def loggable_tables(names: list) -> str:
    """Join the LLM's table names for the log, without its free text.

    The LLM may put anything in its table list, part of the question
    included. Only names shaped like ``schema.table`` are logged; anything
    else becomes ``?``, so no personal data or line breaks reach the log.

    Parameters
    ----------
    names : list
        The table names as the LLM gave them.

    Returns
    -------
    str
        The names joined with commas, or ``-`` for none.
    """
    shown = [
        name if TABLE_NAME.fullmatch(str(name)) else "?" for name in names
    ]
    return ",".join(shown) or "-"


def make_graph(
    triage_fn: TriageFn,
    engine_fn: EngineFn,
    metrics_fn: MetricsFn,
    allowed_channels: set[str],
):
    """Build and compile the bot's graph.

    The LLM and PandasAI calls come in as functions, so tests can pass fakes
    and run the whole flow offline.

    Parameters
    ----------
    triage_fn : callable
        Takes the question and returns a ``TriageDecision``.
    engine_fn : callable
        Takes the rewritten question, the tables and Triage's assumptions,
        and returns an ``EngineResult``.
    metrics_fn : callable
        Takes a metric ID and returns an ``EngineResult`` labelled ✅.
    allowed_channels : set of str
        Channels the bot answers in. Everyone in them may ask.

    Returns
    -------
    langgraph.graph.state.CompiledStateGraph
        The compiled graph, with no checkpointer.
    """

    def intake_node(state: BotState) -> dict:
        """Parse the Slack event and apply the Intake guardrails."""
        question_id = uuid.uuid4().hex[:12]
        parsed = parse_event(state["event"])
        reason = check_access_and_length(
            parsed["question"], parsed["channel_id"], allowed_channels
        )
        if reason:
            log_step(question_id, "intake", "blocked", reason=reason)
            return {
                **parsed,
                "question_id": question_id,
                "blocked_reason": reason,
                "reply": format_blocked(reason),
            }
        log_step(question_id, "intake", "pass")
        return {**parsed, "question_id": question_id, "blocked_reason": None}

    def triage_node(state: BotState) -> dict:
        """Decide whether to answer the question and from which tables.

        A failed call or a decision the graph can't use ends the run with the
        "couldn't answer" reply, so every question gets a reply and a logged
        outcome.
        """
        question_id = state["question_id"]
        try:
            decision = triage_fn(state["question"])
            route = decision["route"]
            tables = list(decision["tables"])
            rewritten = str(decision["rewritten_question"])
            assumptions = list(decision["assumptions"])
            reason = str(decision["reason"])
            metric = str(decision["metric"])
            # Only for the log; a decision without it still works.
            llm_tables = list(decision.get("llm_tables", []))
        except Exception as error:  # Any failure becomes "couldn't answer".
            details = {"error": type(error).__name__}
            # A table name outside the v1 tables: the error carries the names.
            if getattr(error, "tables", None):
                details["llm_tables"] = loggable_tables(list(error.tables))
            log_step(question_id, "triage", "error", **details)
            return {"route": "error", "reply": format_couldnt_answer(question_id)}
        if (
            route not in TRIAGE_ROUTES
            or (route != "refuse" and not (tables and rewritten))
            or (route == "verified" and not metric)
        ):
            log_step(question_id, "triage", "error", error="invalid_decision")
            return {"route": "error", "reply": format_couldnt_answer(question_id)}
        details = {"tables": ",".join(tables) or "-", "metric": metric or "-"}
        if route == "refuse":
            # The tables the LLM named, so a refusal in code can be explained.
            details["llm_tables"] = loggable_tables(llm_tables)
        log_step(question_id, "triage", route, **details)
        if route == "refuse":
            return {"route": route, "tables": [], "reply": format_refusal(reason)}
        return {
            "route": route,
            "tables": tables,
            "rewritten_question": rewritten,
            "assumptions": assumptions,
            "metric": metric,
        }

    def engine_node(state: BotState) -> dict:
        """Run the rewritten question on the tables Triage named."""
        try:
            outcome = engine_fn(
                state["rewritten_question"],
                state["tables"],
                state.get("assumptions", []),
            )
            update = lane_update(state, outcome)
        except Exception as error:  # Any failure becomes "couldn't answer".
            error_name = type(error).__name__
            log_step(state["question_id"], "engine", "error", error=error_name)
            return {"engine_ok": False, "result": "", "query": ""}
        decision = "ok" if update["engine_ok"] else "no_answer"
        log_step(state["question_id"], "engine", decision)
        return update

    def metrics_node(state: BotState) -> dict:
        """Run the stored query of the metric Triage checked."""
        try:
            update = lane_update(state, metrics_fn(state["metric"]))
        except Exception as error:  # Any failure becomes "couldn't answer".
            error_name = type(error).__name__
            log_step(state["question_id"], "metrics", "error", error=error_name)
            return {"engine_ok": False, "result": "", "query": ""}
        decision = "ok" if update["engine_ok"] else "no_answer"
        log_step(state["question_id"], "metrics", decision, metric=state["metric"])
        return update

    def output_node(state: BotState) -> dict:
        """Fill the answer template, and the query as a second message."""
        if state.get("engine_ok"):
            reply = format_answer(
                state["label"],
                state["rewritten_question"],
                state["result"],
                state["tables"],
                state.get("assumptions", []),
                state["question_id"],
            )
            log_step(state["question_id"], "output", "answer")
            return {"reply": reply, "query_reply": format_query(state["query"])}
        reply = format_couldnt_answer(state["question_id"])
        log_step(state["question_id"], "output", "couldnt_answer")
        return {"reply": reply, "query_reply": None}

    workflow = StateGraph(BotState)

    workflow.add_node("intake", intake_node)
    workflow.add_node("triage", triage_node)
    workflow.add_node("engine", engine_node)
    workflow.add_node("metrics", metrics_node)
    workflow.add_node("output", output_node)

    workflow.set_entry_point("intake")

    workflow.add_conditional_edges(
        "intake",
        route_after_intake,
        {"triage": "triage", "end": END},
    )
    workflow.add_conditional_edges(
        "triage",
        route_after_triage,
        {"engine": "engine", "metrics": "metrics", "end": END},
    )
    workflow.add_edge("engine", "output")
    workflow.add_edge("metrics", "output")
    workflow.add_edge("output", END)

    return workflow.compile(name="ask_data_bot")


def answer(graph, event: dict) -> str | None:
    """Run one Slack mention through the graph and return the first reply.

    An answer's query, the second message, is in the state as
    ``query_reply``; this returns only the first message.

    Parameters
    ----------
    graph : langgraph.graph.state.CompiledStateGraph
        The graph from ``make_graph``.
    event : dict
        A Slack ``app_mention`` event.

    Returns
    -------
    str or None
        The first text to post in the thread, or ``None`` to post nothing.
    """
    state = graph.invoke({"event": event})
    return state.get("reply")
