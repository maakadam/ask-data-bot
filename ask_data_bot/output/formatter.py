"""Output formatter: every reply the bot posts comes from a template here.

No LLM writes any of this text, so a number can't change after it was checked.
"""

from ask_data_bot.config import ANALYSIS_DATE
from ask_data_bot.intake.guardrails import MAX_QUESTION_LENGTH

BLOCKED_REPLIES = {
    "empty": "Ask me a question after the mention, for example: "
    "how much revenue did we make last month?",
    "too_long": f"That message is too long. Please keep the question to at most "
    f"{MAX_QUESTION_LENGTH} characters.",
}

REFUSAL = "We don't have that data."

COULDNT_ANSWER = "🔍 I couldn't answer this. Try rephrasing, or ask in #analytics."

WORKING_ON_IT = "Working on it…"


def escape_slack(text: str) -> str:
    """Escape the characters Slack reads as links and mentions.

    Slack reads ``<...>`` as a link or mention, even inside a code block, so
    text from Triage or the Engine could ping a channel or show up garbled.

    Parameters
    ----------
    text : str
        Text that did not come from a template.

    Returns
    -------
    str
        The text with ``&``, ``<`` and ``>`` escaped.
    """
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def format_blocked(reason: str) -> str | None:
    """Return the early reply for a blocked message.

    Parameters
    ----------
    reason : str
        Why Intake blocked it.

    Returns
    -------
    str or None
        The reply, or ``None`` for a channel outside the allowlist: the bot
        posts nothing there.
    """
    return BLOCKED_REPLIES.get(reason)


def format_working() -> str:
    """Return the early reply posted once Intake lets a question through.

    Returns
    -------
    str
        The reply.
    """
    return WORKING_ON_IT


def format_refusal(reason: str = "") -> str:
    """Return the reply when Triage refuses a question.

    Parameters
    ----------
    reason : str, optional
        Why it was refused, from Triage. The LLM writes most reasons, so it
        is escaped.

    Returns
    -------
    str
        "We don't have that data: {reason}", or the fixed sentence without a
        reason.
    """
    reason = reason.strip()
    if not reason:
        return REFUSAL
    return f"We don't have that data: {escape_slack(reason)}"


def format_answer(
    result: str,
    tables: list[str],
    query: str,
    assumptions: list[str],
    question_id: str,
) -> str:
    """Return the final answer, labelled 🔍 (every v1 answer is exploratory).

    Parameters
    ----------
    result : str
        The result from the Engine, already as text.
    tables : list of str
        The tables the answer is based on.
    query : str
        The query that produced the result.
    assumptions : list of str
        Assumptions made on the way, from Triage and the Engine.
    question_id : str
        The question ID used in the log.

    Returns
    -------
    str
        The reply, in Slack markdown.
    """
    lines = [
        "🔍 *Check before sharing:* not a defined metric.",
        "",
        escape_slack(result),
        "",
        "*Based on:* " + ", ".join(f"`{escape_slack(name)}`" for name in tables),
    ]
    if assumptions:
        lines.append("*Assumptions:*")
        lines.extend(f"• {escape_slack(item)}" for item in assumptions)
    # Triple backticks in the query would close the code block early.
    query = escape_slack(query.replace("```", "")).strip()
    lines.append("*Query:*")
    lines.append(f"```{query}```" if query else "(no query)")
    lines.append(
        f"_Data up to {ANALYSIS_DATE.isoformat()} · Question ID: {question_id}_"
    )
    return "\n".join(lines)


def format_couldnt_answer(question_id: str) -> str:
    """Return the reply when the Engine couldn't answer.

    Parameters
    ----------
    question_id : str
        The question ID used in the log.

    Returns
    -------
    str
        The reply.
    """
    return f"{COULDNT_ANSWER}\n_Question ID: {question_id}_"
