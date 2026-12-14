"""Output formatter: every reply the bot posts comes from a template here.

No LLM writes any of this text, so a number can't change after it was checked.
"""

import math
from numbers import Integral, Number

import pandas as pd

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

NO_DATA = "No data for that period."

# A longer table is posted cut at this many rows, with a note saying so.
MAX_TABLE_ROWS = 100

# A longer result is cut at a line end, with a note. Slack refuses a message
# over about 40,000 characters, and the asker would get no reply at all.
MAX_RESULT_CHARS = 8000

TEXT_CUT_NOTE = "_Cut to fit one message._"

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


def format_number(value) -> str:
    """Format a number with thousands separators.

    Parameters
    ----------
    value : numbers.Number
        An int, float, Decimal or NumPy number.

    Returns
    -------
    str
        Integers as they are; other numbers with up to 4 decimals, or 3
        significant digits when that needs more, so a small number is never
        rounded to ``0`` (0.00004 stays ``0.00004``). Zero is ``0``, never
        ``-0``.
    """
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, Integral):
        return f"{value:,}"
    value = float(value)
    if not math.isfinite(value):
        return str(value)
    if value == 0:
        return "0"
    if value.is_integer():
        return f"{int(value):,}"
    # Up to 4 decimals. A smaller number keeps its first digit and two more,
    # so it never rounds to 0: 0.00004 has its first digit at the 5th decimal.
    decimals = 4
    if abs(value) < 1:
        decimals = max(4, 2 - math.floor(math.log10(abs(value))))
    return f"{value:,.{decimals}f}".rstrip("0").rstrip(".")


def format_cell(value):
    """Format one table cell: numbers as ``format_number``, empty as blank."""
    # A list or array in a cell is left as it is: pd.isna can't check it.
    if not pd.api.types.is_scalar(value):
        return value
    if pd.isna(value):
        return ""
    if isinstance(value, Number):
        return format_number(value)
    # A date without a time shows as 2026-08-01, not 2026-08-01 00:00:00.
    if isinstance(value, pd.Timestamp) and value == value.normalize():
        return value.date().isoformat()
    return value


def is_no_data(result) -> bool:
    """Tell whether a result is an empty period.

    Parameters
    ----------
    result : int, float, str or pandas.DataFrame
        The raw result from the lane.

    Returns
    -------
    bool
        True for a table with no rows, a table of only empty cells (a SUM over
        no rows gives NULL) or a NaN. An infinity (a division by zero) is not
        an empty period: it shows as it is.
    """
    if isinstance(result, pd.DataFrame):
        return result.empty or bool(result.isna().all(axis=None))
    if isinstance(result, Number) and not isinstance(result, bool):
        return math.isnan(float(result))
    return False


def cut_text(text: str) -> str:
    """Cut text to at most ``MAX_RESULT_CHARS``, at the last line end.

    Parameters
    ----------
    text : str
        The text to cut.

    Returns
    -------
    str
        The text as it is when short enough; otherwise its whole lines up to
        the limit (or the first ``MAX_RESULT_CHARS`` characters of one long
        line).
    """
    if len(text) <= MAX_RESULT_CHARS:
        return text
    text = text[:MAX_RESULT_CHARS]
    if "\n" in text:
        text = text.rsplit("\n", 1)[0]
    return text


def format_result(result) -> str:
    """Turn a lane's raw result into the text of the answer.

    Parameters
    ----------
    result : int, float, str or pandas.DataFrame
        The raw result from the lane.

    Returns
    -------
    str
        "No data for that period." for an empty period (``is_no_data``);
        text as it is; a number with ``format_number``; a table of one cell
        as ``name: value`` (for example ``revenue_usd: 97,036``); any other
        table with its numbers formatted, in a code block, cut at
        ``MAX_TABLE_ROWS`` rows. A table or text over ``MAX_RESULT_CHARS``
        is cut too. A note says when anything was cut.
    """
    if is_no_data(result):
        return NO_DATA
    if isinstance(result, pd.DataFrame) and result.shape != (1, 1):
        table = result.head(MAX_TABLE_ROWS).map(format_cell)
        lines = cut_text(table.to_string(index=False)).splitlines()
        text = "```\n" + "\n".join(lines) + "\n```"
        # The first line is the header; the rest are rows.
        shown = max(len(lines) - 1, 0)
        if shown < len(result):
            text += f"\n_Showing {shown:,} of {len(result):,} rows._"
        return text
    if isinstance(result, pd.DataFrame):
        name, value = result.columns[0], format_cell(result.iat[0, 0])
        # An unnamed column (0 from a pandas Series) is no label.
        text = f"{name}: {value}"
        if not (isinstance(name, str) and name.strip()):
            text = str(value)
    elif isinstance(result, Number):
        return format_number(result)
    else:
        text = str(result)
    if len(text) > MAX_RESULT_CHARS:
        return f"{cut_text(text)}\n{TEXT_CUT_NOTE}"
    return text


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
    result,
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
    result : int, float, str or pandas.DataFrame
        The raw result from the lane; ``format_result`` turns it into text.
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
        escape_slack(format_result(result).rstrip().lstrip("\n")),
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
