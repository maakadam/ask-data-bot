"""Intake guardrails: block messages before any LLM call."""

MAX_QUESTION_LENGTH = 500


def check_access_and_length(
    question: str,
    user_id: str,
    channel_id: str,
    allowed_channels: set[str],
    allowed_users: set[str],
) -> str | None:
    """Return why a message is blocked, or ``None`` if it may go on.

    Parameters
    ----------
    question : str
        The question, with the bot mention removed.
    user_id : str
        Slack ID of the person who asked.
    channel_id : str
        Slack ID of the channel the question was asked in.
    allowed_channels : set of str
        Channels the bot answers in.
    allowed_users : set of str
        People who may ask. An empty set lets everyone in an allowed channel ask.

    Returns
    -------
    str or None
        ``"channel"``, ``"user"``, ``"empty"`` or ``"too_long"``, or ``None``.
    """
    if channel_id not in allowed_channels:
        return "channel"
    if allowed_users and user_id not in allowed_users:
        return "user"
    if not question:
        return "empty"
    if len(question) > MAX_QUESTION_LENGTH:
        return "too_long"
    return None
