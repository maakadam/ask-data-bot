"""Input parser: pulls the question and its context out of a Slack mention."""

import re

# Slack writes a mention as <@U123ABC>. Strip it so only the question is left.
MENTION_PATTERN = re.compile(r"<@[A-Z0-9]+>")


def parse_event(event: dict) -> dict:
    """Pull the question, who asked and where out of a Slack mention event.

    Parameters
    ----------
    event : dict
        A Slack ``app_mention`` event.

    Returns
    -------
    dict
        ``question``, ``user_id``, ``channel_id`` and ``thread_ts``. The thread
        is the message's own thread, or the message itself if it starts one.
    """
    text = event.get("text", "")
    question = MENTION_PATTERN.sub("", text).strip()
    return {
        "question": question,
        "user_id": event.get("user", ""),
        "channel_id": event.get("channel", ""),
        "thread_ts": event.get("thread_ts") or event.get("ts", ""),
    }
