"""The Router: Triage's one LLM call, and the code that checks it.

The LLM recommends tables, a metric, a route and a rewritten question; code
checks it against the brakes in docs/MVP.md (Triage), and the safer side wins.
"""

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from ask_data_bot.config import ANALYSIS_DATE, last_complete_month
from ask_data_bot.graph import TriageDecision
from ask_data_bot.triage.index import V1_NOTES, describe_tables, load_tables
from ask_data_bot.verified.metrics import METRICS

PROMPTS_DIR = Path(__file__).parent / "prompts"


class UnknownTablesError(ValueError):
    """The LLM named tables outside the v1 tables; ``tables`` holds them for the log."""

    def __init__(self, tables: list[str]):
        super().__init__(f"Router named tables outside the v1 tables: {tables!r}")
        self.tables = tables


class RouterReply(BaseModel):
    """The reply the LLM must give, enforced by structured output."""

    # First, so the model names what no table holds before it picks tables
    # (otherwise it answers with a stand-in column).
    missing: list[str] = Field(
        description="The parts of the question that no listed measure or column "
        "holds and no table description covers, or an empty list."
    )
    # Plain strings, not a list of the known names: the model must be able to
    # name a table outside the v1 tables, so check_route() can catch it.
    tables: list[str] = Field(
        description="The tables the question needs, or an empty list."
    )
    # Plain text, not a list of the IDs: check_metric() catches a wrong one.
    metric: str = Field(
        description="For verified: the ID of the verified metric the question "
        "asks for. Empty otherwise."
    )
    assumptions: list[str] = Field(
        description="How words with more than one meaning were read, never "
        "dates or periods."
    )
    route: Literal["exploratory", "verified", "refuse"] = Field(
        description="verified if the question asks for exactly one verified "
        "metric, exploratory if the tables hold the data, else refuse."
    )
    reason: str = Field(
        description="For refuse: one short sentence on why. Empty otherwise."
    )
    rewritten_question: str = Field(
        description="For exploratory and verified: the question restated "
        "precisely. Empty for refuse."
    )


def load_prompt(name: str) -> str:
    """Read a prompt template, such as ``"system.md"``, from ``prompts/``."""
    return (PROMPTS_DIR / name).read_text(encoding="utf-8")


def describe_metrics() -> str:
    """List the verified metrics for the prompt, one line each."""
    return "\n".join(
        f"- {metric_id} ({metric['table']}): {metric['description']}"
        for metric_id, metric in METRICS.items()
    )


def build_prompt(tables: list[dict]) -> str:
    """Fill the system prompt with the analysis date, the tables and metrics."""
    notes = "\n".join(f"- {note}" for note in V1_NOTES) or "(none)"
    return load_prompt("system.md").format(
        analysis_date=ANALYSIS_DATE.isoformat(),
        last_month=last_complete_month(),
        tables=describe_tables(tables),
        metrics=describe_metrics(),
        notes=notes,
    )


def check_route(reply: RouterReply, known: set[str]) -> tuple[str, list[str], str]:
    """Check the LLM's recommended route against the brakes.

    Parameters
    ----------
    reply : RouterReply
        The LLM's reply.
    known : set of str
        The v1 table names, from ``load_tables``.

    Returns
    -------
    tuple of (str, list of str, str)
        The route (``"exploratory"`` for any answer, or ``"refuse"``), the
        tables and the refusal reason (may be empty). ``check_metric`` then
        decides whether an answer is verified.

    Raises
    ------
    UnknownTablesError
        If an answer names a table outside the v1 tables.
    """
    # A refusal wins whatever tables came with it: the safer side.
    if reply.route == "refuse":
        return "refuse", [], reply.reason.strip()
    # Something the question needs isn't in any table: refuse, even if the
    # LLM recommended an answer. Its reason may be empty here.
    if any(part.strip() for part in reply.missing):
        return "refuse", [], reply.reason.strip()
    unknown = [name for name in reply.tables if name not in known]
    if unknown:
        raise UnknownTablesError(unknown)
    # Keep the order the LLM gave, without repeats.
    tables = list(dict.fromkeys(reply.tables))
    if not tables:
        # An answer needs a table; the LLM's reason is for refusals only.
        return "refuse", [], ""
    # Several tables are fine: the Engine joins them.
    return "exploratory", tables, ""


def check_metric(reply: RouterReply, tables: list[str]) -> str:
    """Return the metric ID if it is listed and on exactly its table, else ``""``.

    ``""`` sends the answer to the exploratory lane, the safer side.
    """
    if reply.route != "verified":
        return ""
    metric_id = reply.metric.strip()
    if metric_id not in METRICS or tables != [METRICS[metric_id]["table"]]:
        return ""
    return metric_id


def make_router(llm, tables: list[dict] | None = None):
    """Return the ``triage_fn`` the graph calls for each question.

    Parameters
    ----------
    llm : langchain_core.language_models.BaseChatModel
        The chat model, for example ``ChatOpenAI``. Tests pass a fake.
    tables : list of dict, optional
        The v1 tables. Read from the table files if not given.

    Returns
    -------
    callable
        ``triage(question) -> TriageDecision``. It raises if the LLM fails or
        names an unknown table; the graph turns that into couldn't answer.
    """
    if tables is None:
        tables = load_tables()
    # Both prompts are read once here, so a missing file fails at startup.
    prompt = build_prompt(tables)
    request = load_prompt("request.md")
    known = {table["table"] for table in tables}
    router_llm = llm.with_structured_output(RouterReply)

    def triage(question: str) -> TriageDecision:
        """Get the LLM's recommendation, then check it in code."""
        messages = [("system", prompt), ("human", request.format(question=question))]
        reply = router_llm.invoke(messages)
        route, checked_tables, reason = check_route(reply, known)
        # As the LLM gave them, for the log: check_route drops them on refusal.
        llm_tables = list(reply.tables)
        if route == "refuse":
            return {
                "route": route,
                "tables": [],
                "rewritten_question": "",
                "assumptions": [],
                "reason": reason,
                "metric": "",
                "llm_tables": llm_tables,
            }
        metric = check_metric(reply, checked_tables)
        if metric:
            # The stored query has one fixed meaning: the reply shows it, not
            # the LLM's rewrite or readings, which the query never followed.
            return {
                "route": "verified",
                "tables": checked_tables,
                "rewritten_question": METRICS[metric]["read_as"],
                "assumptions": [],
                "reason": "",
                "metric": metric,
                "llm_tables": llm_tables,
            }
        # Without a rewrite the Engine gets the user's own words.
        rewritten = reply.rewritten_question.strip() or question
        return {
            "route": route,
            "tables": checked_tables,
            "rewritten_question": rewritten,
            "assumptions": list(reply.assumptions),
            "reason": "",
            "metric": "",
            "llm_tables": llm_tables,
        }

    return triage
