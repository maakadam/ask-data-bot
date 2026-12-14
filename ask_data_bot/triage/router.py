"""The Router: Triage's one LLM call, and the code that checks it.

The LLM matches the question to the tables in the knowledge index, says which
verified metric it asks for (if any), recommends a route (``exploratory``,
``verified`` or ``refuse``, with a short reason for a refusal) and rewrites the
question precisely. Plain code then checks the recommendation
against the brakes in docs/MVP.md (Triage); where they disagree, the safer
side wins. The prompts are Markdown files in ``prompts/``. The LLM comes in as
a parameter, so tests pass a fake and stay offline.
"""

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from ask_data_bot.config import ANALYSIS_DATE, last_complete_month
from ask_data_bot.graph import TriageDecision
from ask_data_bot.triage.index import V1_NOTES, describe_tables, load_index
from ask_data_bot.verified.metrics import METRICS

PROMPTS_DIR = Path(__file__).parent / "prompts"

# The views the index tells the LLM to read the ml snapshots through. They
# count as their tables (docs/MVP.md, Triage), so a name from the LLM is turned
# into the index name before it is checked.
LATEST_VIEWS = {
    "ml.churn_snapshot_latest": "ml.churn_snapshot",
    "ml.trial_snapshot_latest": "ml.trial_snapshot",
}

# The refusal reason for the temporary rule in docs/BACKLOG.md: one table per
# question, until item 17 (joins). The reply puts it after "We don't have that
# data: ".
REASON_SEVERAL_TABLES = "the bot can't yet combine these kinds of data in one question."


class RouterReply(BaseModel):
    """The reply the LLM must give, enforced by structured output."""

    # First, so the model names what no table holds before it picks tables
    # (item 20: question 5 was answered with a stand-in for its split).
    missing: list[str] = Field(
        description="The parts of the question that no listed column holds and "
        "no table description covers, or an empty list."
    )
    # Plain strings, not a list of the known names: the model must be able to
    # name a table outside the index, so check_route() can catch it.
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
    """Read a prompt template from the ``prompts`` folder.

    Parameters
    ----------
    name : str
        The file name, for example ``"system.md"``.

    Returns
    -------
    str
        The template, with ``{placeholders}`` still in it.
    """
    return (PROMPTS_DIR / name).read_text(encoding="utf-8")


def describe_metrics() -> str:
    """List the verified metrics for the prompt: one line per metric.

    Returns
    -------
    str
        ``- ID (table): what it is`` for each metric.
    """
    return "\n".join(
        f"- {metric_id} ({metric['table']}): {metric['description']}"
        for metric_id, metric in METRICS.items()
    )


def build_prompt(tables: list[dict]) -> str:
    """Fill the system prompt with the analysis date, the tables and metrics.

    Parameters
    ----------
    tables : list of dict
        The tables from ``load_index``.

    Returns
    -------
    str
        The system prompt.
    """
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
        The table names in the knowledge index.

    Returns
    -------
    tuple of (str, list of str, str)
        The route (``"exploratory"`` for any answer, a verified one included,
        or ``"refuse"``), the index tables (a ``_latest`` view given as its
        table; empty for a refusal) and the refusal reason (empty for an
        answer, and may be empty for a refusal).
        ``check_metric`` then decides whether an answer is verified.

    Raises
    ------
    ValueError
        If an answer names a table outside the knowledge index: a bad LLM
        reply, which the graph turns into the couldn't-answer reply.
    """
    # A refusal wins whatever tables came with it: the safer side.
    if reply.route == "refuse":
        return "refuse", [], reply.reason.strip()
    # Something the question needs isn't in any table: refuse, even if the
    # LLM recommended an answer (item 20). Its reason may be empty here.
    if any(part.strip() for part in reply.missing):
        return "refuse", [], reply.reason.strip()
    names = [LATEST_VIEWS.get(name, name) for name in reply.tables]
    unknown = [name for name in names if name not in known]
    if unknown:
        raise ValueError(f"Router named tables outside the index: {unknown!r}")
    # Keep the order the LLM gave, without repeats.
    tables = list(dict.fromkeys(names))
    if not tables:
        # An answer needs a table; the LLM's reason is for refusals only.
        return "refuse", [], ""
    # The temporary rule (docs/BACKLOG.md), until item 17.
    if len(tables) > 1:
        return "refuse", [], REASON_SEVERAL_TABLES
    return "exploratory", tables, ""


def check_metric(reply: RouterReply, tables: list[str]) -> str:
    """Check a verified route: the metric must be in the list, on its table.

    Called only for an answer that passed ``check_route``. Anything else goes
    to the exploratory lane, the safer side (docs/MVP.md, Triage).

    Parameters
    ----------
    reply : RouterReply
        The LLM's reply.
    tables : list of str
        The tables ``check_route`` passed.

    Returns
    -------
    str
        The metric ID, or ``""`` for the exploratory lane.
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
        The tables from the knowledge index. Read from the index file if not
        given.

    Returns
    -------
    callable
        Takes the question and returns a ``TriageDecision``. It raises if the
        LLM fails or names a table outside the index; the graph turns that
        into the couldn't-answer reply.
    """
    if tables is None:
        tables = load_index()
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
