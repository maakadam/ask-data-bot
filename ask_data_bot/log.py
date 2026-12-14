"""One log line per step, under the question ID."""

import logging

logger = logging.getLogger("ask_data_bot")


def log_step(question_id: str, step: str, decision: str, **details) -> None:
    """Write one step's decision to the log as ``key=value`` fields.

    Never pass row-level or personal data in ``details``: aggregates and names
    of things only.
    """
    extra = " ".join(f"{key}={value}" for key, value in details.items())
    logger.info(
        "question_id=%s step=%s decision=%s %s", question_id, step, decision, extra
    )
