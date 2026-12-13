"""Intake guardrails: block messages before any LLM call."""

MAX_QUESTION_LENGTH = 500


def check_access_and_length(
    question: str,
    channel_id: str,
    allowed_channels: set[str],
) -> str | None:
    """Return why a message is blocked, or ``None`` if it may go on.

    Everyone in an allowed channel may ask: there is no per-user allowlist.

    Parameters
    ----------
    question : str
        The question, with the bot mention removed.
    channel_id : str
        Slack ID of the channel the question was asked in.
    allowed_channels : set of str
        Channels the bot answers in.

    Returns
    -------
    str or None
        ``"channel"``, ``"empty"`` or ``"too_long"``, or ``None``.
    """
    if channel_id not in allowed_channels:
        return "channel"
    if not question:
        return "empty"
    if len(question) > MAX_QUESTION_LENGTH:
        return "too_long"
    return None
