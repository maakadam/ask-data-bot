"""The Router: decides whether the bot answers a question.

The LLM only matches the question to the tables in the knowledge index. Plain
code then decides the route: answer from one v1 view, or refuse with "not in
the bot yet" or "we don't have that data", plus a fixed sentence on what the
bot can answer. The prompts are Markdown files in ``prompts/``. The LLM comes
in as a parameter, so tests pass a fake and stay offline.
"""

from pathlib import Path

from pydantic import BaseModel, Field

from ask_data_bot.analysis_date import ANALYSIS_DATE, last_complete_month
from ask_data_bot.graph import TriageDecision
from ask_data_bot.triage.index import (
    V1_NOTES,
    V1_SUGGESTION,
    V1_VIEWS,
    describe_tables,
    load_index,
)

PROMPTS_DIR = Path(__file__).parent / "prompts"


class RouterReply(BaseModel):
    """The reply the LLM must give, enforced by structured output."""

    # Plain strings, not a list of the known names: the model must be able to
    # name a table outside the index, so decide_route() can catch it.
    tables: list[str] = Field(
        description="The tables the question needs, or an empty list."
    )
    assumptions: list[str] = Field(
        description="How words with more than one meaning were read, never "
        "dates or periods."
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


def build_prompt(tables: list[dict]) -> str:
    """Fill the system prompt with the analysis date and the index's tables.

    Parameters
    ----------
    tables : list of dict
        The tables from ``load_index``.

    Returns
    -------
    str
        The system prompt.
    """
    return load_prompt("system.md").format(
        analysis_date=ANALYSIS_DATE.isoformat(),
        last_month=last_complete_month(),
        tables=describe_tables(tables),
        notes="\n".join(f"- {note}" for note in V1_NOTES),
    )


def decide_route(names: list[str], known: set[str]) -> tuple[str, str]:
    """Decide the route from the tables the LLM matched.

    Parameters
    ----------
    names : list of str
        The table names from the LLM.
    known : set of str
        The table names in the knowledge index.

    Returns
    -------
    tuple of (str, str)
        The route and the view. The view is empty unless the route is
        ``"answer"``.

    Raises
    ------
    ValueError
        If a name is not in the knowledge index.
    """
    unknown = [name for name in names if name not in known]
    if unknown:
        raise ValueError(f"Router named tables outside the index: {unknown!r}")
    distinct = set(names)
    if not distinct:
        return "no_data", ""
    if len(distinct) > 1:
        return "not_yet", ""
    view = distinct.pop()
    if view not in V1_VIEWS:
        return "not_yet", ""
    return "answer", view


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
        """Match the question to tables, then decide the route in code."""
        messages = [("system", prompt), ("human", request.format(question=question))]
        reply = router_llm.invoke(messages)
        route, view = decide_route(reply.tables, known)
        return {
            "route": route,
            "view": view,
            "assumptions": list(reply.assumptions),
            "suggestion": "" if route == "answer" else V1_SUGGESTION,
        }

    return triage
