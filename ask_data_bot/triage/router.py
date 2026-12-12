"""The Router: decides with the LLM whether the bot answers a question.

It answers from one v1 view, or refuses with "not in the bot yet" or
"we don't have that data". The LLM comes in as a parameter, so tests pass a
fake and stay offline.
"""

from typing import Literal

from pydantic import BaseModel, Field

from ask_data_bot.graph import TriageDecision
from ask_data_bot.triage.index import (
    V1_NOTES,
    V1_VIEWS,
    describe_tables,
    load_index,
)

PROMPT = """You are the Triage step of a Slackbot that answers questions about \
company data. Decide whether the bot can answer the question, using only the \
tables listed below. Never answer with a near match.

Tables in the bot:
{in_bot}

Tables we have that are not in the bot yet:
{not_yet}

Notes on what the bot can't answer yet:
{notes}

Rules:
- "answer": one table in the bot answers the question on its own, and no note \
above rules it out. Set view to that table's name exactly as written above.
- "not_yet": a table that is not in the bot yet has the data, by its \
description, or the question needs two or more tables together, or a note \
above says so. Splitting a measure from one table by a column of another table \
(for example revenue by country) needs two tables.
- "no_data": no table above has the data, by its description. This is also \
the route when the bot can't answer and no not-yet table covers it: "not_yet" \
is never a catch-all.
- For "not_yet" and "no_data", leave view empty. In suggestion, offer in one \
short sentence a related question that one table in the bot answers on its \
own, or leave it empty. Never suggest a question about a table that is not in \
the bot yet.
- assumptions: short notes on how you read an unclear word in the question, \
or an empty list. Don't interpret dates or periods such as "last month": the \
next step settles those from the data."""


class RouterReply(BaseModel):
    """The reply the LLM must give, enforced by structured output."""

    route: Literal["answer", "not_yet", "no_data"] = Field(
        description="Whether the bot answers the question, and if not, why not."
    )
    # A plain str, not a list of the v1 views: the model must be able to name
    # another table, so the check in triage() can catch it.
    view: str = Field(description="The table to answer from, or empty.")
    assumptions: list[str] = Field(
        description="How unclear words were read, never dates or periods."
    )
    suggestion: str = Field(
        description="A question one table in the bot answers instead, or empty."
    )


def build_prompt(tables: list[dict]) -> str:
    """Fill the Router prompt with the tables from the knowledge index.

    Parameters
    ----------
    tables : list of dict
        The tables from ``load_index``.

    Returns
    -------
    str
        The system prompt.
    """
    return PROMPT.format(
        in_bot=describe_tables(tables, in_bot=True),
        not_yet=describe_tables(tables, in_bot=False),
        notes="\n".join(f"- {note}" for note in V1_NOTES),
    )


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
        LLM fails or picks a view outside v1; the graph turns that into the
        couldn't-answer reply.
    """
    if tables is None:
        tables = load_index()
    prompt = build_prompt(tables)
    router_llm = llm.with_structured_output(RouterReply)

    def triage(question: str) -> TriageDecision:
        """Ask the LLM whether to answer the question, and from which view."""
        reply = router_llm.invoke([("system", prompt), ("human", question)])
        if reply.route == "answer" and reply.view not in V1_VIEWS:
            raise ValueError(f"Router picked a view outside v1: {reply.view!r}")
        return {
            "route": reply.route,
            "view": reply.view if reply.route == "answer" else "",
            "assumptions": list(reply.assumptions),
            "suggestion": reply.suggestion,
        }

    return triage
