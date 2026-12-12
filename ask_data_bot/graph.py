"""The bot's flow as a LangGraph graph: Intake → Triage → Engine → Output.

One graph run per Slack mention. There is no checkpointer: the Slack thread is
the only memory, so a reply in the thread is a new run.
"""

import uuid
from typing import Callable, TypedDict

from langgraph.graph import END, StateGraph

from ask_data_bot.intake.guardrails import check_access_and_length
from ask_data_bot.intake.parser import parse_event
from ask_data_bot.log import log_step
from ask_data_bot.output.formatter import (
    format_answer,
    format_blocked,
    format_couldnt_answer,
    format_refusal,
)


class TriageDecision(TypedDict):
    """What Triage decided about a question.

    ``route`` is ``"answer"``, ``"no_data"`` or ``"not_yet"``. ``view`` is the
    semantic layer view for an answer, empty for a refusal. ``suggestion`` is
    what to offer instead of a refused question, and may be empty.
    """

    route: str
    view: str
    assumptions: list[str]
    suggestion: str


class EngineResult(TypedDict):
    """What the Engine returned for a question.

    ``ok`` is False when it couldn't answer. ``result`` is the answer as text.
    """

    ok: bool
    result: str
    query: str
    assumptions: list[str]


# The routes Triage may return. Anything else is treated as a Triage error.
TRIAGE_ROUTES = ("answer", "no_data", "not_yet")

TriageFn = Callable[[str], TriageDecision]
EngineFn = Callable[[str, str], EngineResult]


class BotState(TypedDict, total=False):
    """State shared by all nodes. Each node fills in its own keys."""

    event: dict
    question_id: str
    question: str
    user_id: str
    channel_id: str
    thread_ts: str
    blocked_reason: str | None
    route: str
    view: str
    assumptions: list[str]
    engine_ok: bool
    result: str
    query: str
    reply: str | None


def route_after_intake(state: BotState) -> str:
    """End the run if Intake blocked the message, otherwise go to Triage."""
    if state.get("blocked_reason"):
        return "end"
    return "triage"


def route_after_triage(state: BotState) -> str:
    """Go to the Engine for an answer, otherwise end with the refusal."""
    if state.get("route") == "answer":
        return "engine"
    return "end"


def make_graph(
    triage_fn: TriageFn,
    engine_fn: EngineFn,
    allowed_channels: set[str],
    allowed_users: set[str],
):
    """Build and compile the bot's graph.

    The LLM and PandasAI calls come in as functions, so tests can pass fakes
    and run the whole flow offline.

    Parameters
    ----------
    triage_fn : callable
        Takes the question and returns a ``TriageDecision``.
    engine_fn : callable
        Takes the question and the view and returns an ``EngineResult``.
    allowed_channels : set of str
        Channels the bot answers in.
    allowed_users : set of str
        People who may ask. Empty lets everyone in an allowed channel ask.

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
            parsed["question"],
            parsed["user_id"],
            parsed["channel_id"],
            allowed_channels,
            allowed_users,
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
        """Decide whether to answer the question and from which view.

        A failed call or a decision the graph can't use ends the run with the
        "couldn't answer" reply, so every question gets a reply and a logged
        outcome.
        """
        question_id = state["question_id"]
        try:
            decision = triage_fn(state["question"])
            route = decision["route"]
            view = decision["view"]
            assumptions = list(decision["assumptions"])
            suggestion = decision["suggestion"]
        except Exception as error:  # Any failure becomes "couldn't answer".
            log_step(question_id, "triage", "error", error=type(error).__name__)
            return {"route": "error", "reply": format_couldnt_answer(question_id)}
        if route not in TRIAGE_ROUTES or (route == "answer" and not view):
            log_step(question_id, "triage", "error", error="invalid_decision")
            return {"route": "error", "reply": format_couldnt_answer(question_id)}
        log_step(question_id, "triage", route, view=view or "-")
        update = {"route": route, "view": view, "assumptions": assumptions}
        if route != "answer":
            update["reply"] = format_refusal(route, suggestion)
        return update

    def engine_node(state: BotState) -> dict:
        """Run the question on the view Triage picked."""
        try:
            outcome = engine_fn(state["question"], state["view"])
            update = {
                "engine_ok": bool(outcome["ok"]),
                "result": str(outcome["result"]),
                "query": str(outcome["query"]),
                "assumptions": state.get("assumptions", [])
                + list(outcome["assumptions"]),
            }
        except Exception as error:  # Any failure becomes "couldn't answer".
            error_name = type(error).__name__
            log_step(state["question_id"], "engine", "error", error=error_name)
            return {"engine_ok": False, "result": "", "query": ""}
        decision = "ok" if update["engine_ok"] else "no_answer"
        log_step(state["question_id"], "engine", decision)
        return update

    def output_node(state: BotState) -> dict:
        """Fill the answer template."""
        if state.get("engine_ok"):
            reply = format_answer(
                state["result"],
                state["view"],
                state["query"],
                state.get("assumptions", []),
                state["question_id"],
            )
            log_step(state["question_id"], "output", "answer")
        else:
            reply = format_couldnt_answer(state["question_id"])
            log_step(state["question_id"], "output", "couldnt_answer")
        return {"reply": reply}

    workflow = StateGraph(BotState)

    workflow.add_node("intake", intake_node)
    workflow.add_node("triage", triage_node)
    workflow.add_node("engine", engine_node)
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
        {"engine": "engine", "end": END},
    )
    workflow.add_edge("engine", "output")
    workflow.add_edge("output", END)

    return workflow.compile(name="ask_data_bot")


def answer(graph, event: dict) -> str | None:
    """Run one Slack mention through the graph and return the reply.

    Parameters
    ----------
    graph : langgraph.graph.state.CompiledStateGraph
        The graph from ``make_graph``.
    event : dict
        A Slack ``app_mention`` event.

    Returns
    -------
    str or None
        The text to post in the thread, or ``None`` to post nothing.
    """
    state = graph.invoke({"event": event})
    return state.get("reply")
