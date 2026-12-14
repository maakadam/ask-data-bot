"""The one place the eval touches your bot.

run_eval.py calls ask_bot() once per question and checks what it returns.
"""

import sys
from functools import cache

from ask_data_bot.graph import answer
from ask_data_bot.main import build_graph

# A made-up channel, allowed only in the eval's graph: Intake's channel check
# still runs, and nothing is posted to Slack.
EVAL_CHANNEL = "eval"

# Every answer starts with 🔍 or ✅. On Windows, output sent to a pipe or a
# file is cp1252, which has no emoji, so run_eval.py would crash printing a
# failure before it saves the run.
sys.stdout.reconfigure(encoding="utf-8")


@cache
def get_graph():
    """Build the bot's graph on the first question, not on import."""
    try:
        return build_graph({EVAL_CHANNEL})
    except Exception as error:
        # SystemExit stops the run: otherwise each question would try again,
        # and a 0-of-20 run would be saved as if it were a score.
        raise SystemExit(f"Couldn't build the bot: {type(error).__name__}: {error}")


def ask_bot(question: str) -> str:
    """Send the question through the bot's graph and return its answer.

    Only the first message, without its last line, the footer ("Data up to
    2026-09-24 · Question ID: …"): the footer's date, and the query in the
    second message, would let a number check pass on any answer.
    """
    event = {"text": question, "channel": EVAL_CHANNEL, "ts": "0"}
    reply = answer(get_graph(), event) or ""
    lines = reply.splitlines()
    if lines and lines[-1].startswith("_Data up to "):
        lines = lines[:-1]
    return "\n".join(lines)
