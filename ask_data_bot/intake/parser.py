"""Input parser: pulls the question and its context out of a Slack mention."""

import re

# Slack writes a mention as <@U123ABC> or <@U123ABC|name>. Only the mention at
# the start (the bot) is removed: a mention inside the question is part of it.
LEADING_MENTION_PATTERN = re.compile(r"^\s*<@[A-Z0-9]+(\|[^>]*)?>")


def parse_event(event: dict) -> dict:
    """Return ``question``, ``channel_id`` and ``thread_ts`` from an ``app_mention``.

    Who asked is not kept: nothing in the bot needs it.
    """
    text = event.get("text", "")
    question = LEADING_MENTION_PATTERN.sub("", text).strip()
    return {
        "question": question,
        "channel_id": event.get("channel", ""),
        "thread_ts": event.get("thread_ts") or event.get("ts", ""),
    }
