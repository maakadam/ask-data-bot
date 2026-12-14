"""One log line per step, under the question ID."""

import logging

logger = logging.getLogger("ask_data_bot")


def log_step(question_id: str, step: str, decision: str, **details) -> None:
    """Write one step's decision to the log.

    The timestamp comes from the logging format. Never pass row-level data or
    personal data in ``details``: aggregates and names of things only.

    Parameters
    ----------
    question_id : str
        The question ID that ties all steps of one question together.
    step : str
        The step: intake, triage, engine, metrics, output or slack.
    decision : str
        What the step decided, for example ``"answer"`` or ``"blocked"``.
    **details
        Short extra fields, for example the view Triage picked.
    """
    extra = " ".join(f"{key}={value}" for key, value in details.items())
    logger.info(
        "question_id=%s step=%s decision=%s %s", question_id, step, decision, extra
    )
