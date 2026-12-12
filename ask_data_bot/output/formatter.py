"""Output formatter: every reply the bot posts comes from a template here.

No LLM writes any of this text, so a number can't change after it was checked.
"""

from ask_data_bot.intake.guardrails import MAX_QUESTION_LENGTH

BLOCKED_REPLIES = {
    "user": "Sorry, you don't have access to this bot yet.",
    "empty": "Ask me a question after the mention, for example: "
    "how much revenue did we make last month?",
    "too_long": f"That message is too long. Please keep the question under "
    f"{MAX_QUESTION_LENGTH} characters.",
}

REFUSAL_REPLIES = {
    "no_data": "We don't have that data.",
    "not_yet": "That data isn't in the bot yet. For now I can answer questions "
    "about payments and users.",
}

COULDNT_ANSWER = "🔍 I couldn't answer this. Try rephrasing, or ask in #analytics."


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


def format_refusal(route: str, suggestion: str = "") -> str:
    """Return the early reply when Triage refuses a question.

    Parameters
    ----------
    route : str
        ``"no_data"`` or ``"not_yet"``.
    suggestion : str, optional
        What the bot can offer instead, from Triage.

    Returns
    -------
    str
        The reply.
    """
    reply = REFUSAL_REPLIES[route]
    if suggestion:
        reply = f"{reply} {suggestion}"
    return reply


def format_answer(
    result: str,
    view: str,
    query: str,
    assumptions: list[str],
    question_id: str,
) -> str:
    """Return the final answer, labelled 🔍 (every v1 answer is exploratory).

    Parameters
    ----------
    result : str
        The result from the Engine, already as text.
    view : str
        The semantic layer view the answer is based on.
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
        result,
        "",
        f"*Based on:* the `{view}` view.",
    ]
    if assumptions:
        lines.append("*Assumptions:*")
        lines.extend(f"• {item}" for item in assumptions)
    lines.extend(["*Query:*", f"```{query}```", f"_Question ID: {question_id}_"])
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
