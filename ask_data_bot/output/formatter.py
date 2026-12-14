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

COULDNT_ANSWER = "I couldn't answer this. Try rephrasing, or ask the analytics team."

# The first line of an answer, by the label the lane set. An unknown label
# gets the 🔍 line, so an answer is never shown as verified by mistake.
LABEL_LINES = {
    "🔍": "🔍 *Check before sharing:* the AI wrote this query from your question.",
    "✅": "✅ *Verified:* from a checked, stored query.",
}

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
    label: str,
    rewritten_question: str,
    result: str,
    tables: list[str],
    assumptions: list[str],
    question_id: str,
) -> str:
    """Return the final answer, the same template for both lanes.

    Top to bottom: the label line, "I read this as: …", the result, "Based
    on:", the assumptions if any, the footer (docs/MVP.md, Output). The query
    is a second message, from ``format_query``.

    Parameters
    ----------
    label : str
        ``"🔍"`` or ``"✅"``, set by the lane.
    rewritten_question : str
        The question as Triage restated it.
    result : str
        The result from the lane, already as text.
    tables : list of str
        The tables the query used.
    assumptions : list of str
        Assumptions made on the way, from Triage and the lane.
    question_id : str
        The question ID used in the log.

    Returns
    -------
    str
        The reply, in Slack markdown.
    """
    lines = [
        LABEL_LINES.get(label, LABEL_LINES["🔍"]),
        # One line: a newline in the rewrite would break the layout.
        f"I read this as: {escape_slack(' '.join(rewritten_question.split()))}",
        "",
        # Blank lines from the lane would push "Based on:" far down. Leading
        # spaces stay: a table's header line may need them to line up.
        escape_slack(result.rstrip().lstrip("\n")),
        "",
        "*Based on:* " + ", ".join(f"`{escape_slack(name)}`" for name in tables),
    ]
    if assumptions:
        lines.append("*Assumptions:*")
        lines.extend(f"• {escape_slack(item)}" for item in assumptions)
    lines.append(
        f"_Data up to {ANALYSIS_DATE.isoformat()} · Question ID: {question_id}_"
    )
    return "\n".join(lines)


def format_query(query: str) -> str | None:
    """Return the second message of an answer: the query that ran.

    Parameters
    ----------
    query : str
        The query from the lane.

    Returns
    -------
    str or None
        "Query:" and the query in a code block, or ``None`` when there is no
        query: then no second message is posted.
    """
    # Backticks in the query could close the code block early.
    query = escape_slack(query.replace("`", "")).strip()
    if not query:
        return None
    return f"*Query:*\n```{query}```"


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
