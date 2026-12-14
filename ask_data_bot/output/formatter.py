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

# The Engine gives a rate as a percent in a column named like this; Output
# adds the % sign. It never guesses a rate from the value.
PERCENT_SUFFIX = "_pct"

# The first line of an answer, by the label the lane set. An unknown label
# gets the 🔍 line, so an answer is never shown as verified by mistake.
LABEL_LINES = {
    "🔍": "🔍 *Check before sharing:* the AI wrote this query from your question.",
    "✅": "✅ *Verified:* from a checked, stored query.",
}

# Posted once Intake lets a question through.
WORKING_ON_IT = "Working on it…"


def escape_slack(text: str) -> str:
    """Escape ``&``, ``<`` and ``>`` in text that didn't come from a template.

    Slack reads ``<...>`` as a link or mention, even inside a code block.
    """
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def format_number(value) -> str:
    """Format a number with thousands separators and up to 4 decimals.

    A small number keeps 3 significant digits, so it never rounds to ``0``;
    zero is never ``-0``.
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


def is_percent(column) -> bool:
    """Tell whether a column holds a percent: its name ends in ``_pct``."""
    return isinstance(column, str) and column.endswith(PERCENT_SUFFIX)


def format_cell(value, percent: bool = False):
    """Format one table cell: numbers as ``format_number``, empty as blank.

    With ``percent``, a number gets a ``%`` sign.
    """
    # A list or array in a cell is left as it is: pd.isna can't check it.
    if not pd.api.types.is_scalar(value):
        return value
    if pd.isna(value):
        return ""
    if isinstance(value, Number):
        sign = "%" if percent and not isinstance(value, bool) else ""
        return format_number(value) + sign
    # A date without a time shows as 2026-08-01, not 2026-08-01 00:00:00.
    if isinstance(value, pd.Timestamp) and value == value.normalize():
        return value.date().isoformat()
    return value


def format_column(column: pd.Series) -> pd.Series:
    """Format a table column's cells; a ``_pct`` column's numbers get a ``%``."""
    percent = is_percent(column.name)
    return column.map(lambda value: format_cell(value, percent))


def is_no_data(result) -> bool:
    """Tell whether a result is an empty period: no rows, only empty cells, or NaN.

    An infinity (a division by zero) is not empty: it shows as it is.
    """
    if isinstance(result, pd.DataFrame):
        return result.empty or bool(result.isna().all(axis=None))
    if isinstance(result, Number) and not isinstance(result, bool):
        return math.isnan(float(result))
    return False


def cut_text(text: str) -> str:
    """Cut text to at most ``MAX_RESULT_CHARS``, at the last line end."""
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
        ``NO_DATA`` for an empty period; a number formatted; a one-cell table
        as ``name: value``; a number in a ``_pct`` column with a ``%``; any
        other table in a code block, cut at
        ``MAX_TABLE_ROWS`` rows. Anything over ``MAX_RESULT_CHARS`` is cut,
        with a note.
    """
    if is_no_data(result):
        return NO_DATA
    if isinstance(result, pd.DataFrame) and result.shape != (1, 1):
        table = result.head(MAX_TABLE_ROWS).apply(format_column)
        lines = cut_text(table.to_string(index=False)).splitlines()
        text = "```\n" + "\n".join(lines) + "\n```"
        # The first line is the header; the rest are rows.
        shown = max(len(lines) - 1, 0)
        if shown < len(result):
            text += f"\n_Showing {shown:,} of {len(result):,} rows._"
        return text
    if isinstance(result, pd.DataFrame):
        name = result.columns[0]
        value = format_cell(result.iat[0, 0], is_percent(name))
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
    """Return the reply for a blocked message (``None``: post nothing)."""
    return BLOCKED_REPLIES.get(reason)


def format_refusal(reason: str = "") -> str:
    """Return the refusal reply, with Triage's reason (escaped) if there is one."""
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
    follows in the thread as an SQL snippet (``slack_app.send_query``).

    Parameters
    ----------
    label : str
        ``"🔍"`` or ``"✅"``, set by the lane.
    rewritten_question : str
        The question as Triage restated it.
    result : int, float, str or pandas.DataFrame
        The lane's raw result.
    tables : list of str
        The tables the query used.
    assumptions : list of str
        From Triage and the lane.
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
    """Return the query as a text message, in a code block (``None``: no query).

    Posted only if the SQL snippet upload fails.
    """
    # Backticks in the query could close the code block early.
    query = escape_slack(query.replace("`", "")).strip()
    if not query:
        return None
    return f"*Query:*\n```{query}```"


def format_couldnt_answer(question_id: str) -> str:
    """Return the reply when the Engine couldn't answer."""
    return f"{COULDNT_ANSWER}\n_Question ID: {question_id}_"
