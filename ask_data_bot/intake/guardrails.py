"""Intake guardrails: block messages before any LLM call."""

MAX_QUESTION_LENGTH = 500


def check_access_and_length(
    question: str,
    channel_id: str,
    allowed_channels: set[str],
) -> str | None:
    """Return ``"channel"``, ``"empty"``, ``"too_long"``, or ``None`` if it may go on.

    Everyone in an allowed channel may ask: there is no per-user allowlist.
    """
    if channel_id not in allowed_channels:
        return "channel"
    if not question:
        return "empty"
    if len(question) > MAX_QUESTION_LENGTH:
        return "too_long"
    return None
