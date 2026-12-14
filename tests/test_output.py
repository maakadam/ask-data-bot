"""Tests of the Output templates. Offline; all values are made up."""

from decimal import Decimal

import numpy as np
import pandas as pd
import pytest

from ask_data_bot.output.formatter import (
    MAX_RESULT_CHARS,
    format_answer,
    format_couldnt_answer,
    format_number,
    format_query,
    format_result,
)


@pytest.mark.parametrize(
    "value, text",
    [
        (97036, "97,036"),
        (np.int64(97036), "97,036"),
        (97036.0, "97,036"),
        (Decimal("97036.00"), "97,036"),
        (1234.5, "1,234.5"),
        (1234567.123456, "1,234,567.1235"),
        (0.53317, "0.5332"),
        (0.0012345, "0.00123"),
        (0.00004, "0.00004"),
        (-0.00001, "-0.00001"),
        (0.0, "0"),
        (-0.0, "0"),
        (True, "True"),
    ],
)
def test_format_number(value, text):
    assert format_number(value) == text


@pytest.mark.parametrize(
    "result, text",
    [
        ("Revenue was $1,234.", "Revenue was $1,234."),
        (1234.0, "1,234"),
        # A one-cell table keeps its column name as the label.
        (pd.DataFrame({"revenue_usd": [Decimal("97036.00")]}), "revenue_usd: 97,036"),
        # A pandas Series without a name becomes column 0: no label.
        (pd.DataFrame({0: [5.0]}), "5"),
        (pd.DataFrame({"month": [pd.Timestamp("2026-08-01")]}), "month: 2026-08-01"),
        # A ratio divided by zero: the period has data.
        (float("inf"), "inf"),
        # A rate comes as a percent in a _pct column, and gets a % sign.
        (pd.DataFrame({"conversion_pct": [53.317]}), "conversion_pct: 53.317%"),
        # Never guessed from the value: a fraction stays a fraction.
        (pd.DataFrame({"conversion_rate": [0.5332]}), "conversion_rate: 0.5332"),
        (53.317, "53.317"),
    ],
)
def test_format_result(result, text):
    assert format_result(result) == text


def test_format_result_table_has_separators_in_its_cells():
    table = pd.DataFrame({"method": ["card", "paypal"], "revenue_usd": [90000.5, None]})
    lines = format_result(table).splitlines()
    assert lines[0] == "```" and lines[-1] == "```"
    assert lines[1].split() == ["method", "revenue_usd"]
    assert lines[2].split() == ["card", "90,000.5"]
    assert lines[3].split() == ["paypal"]  # an empty cell stays blank


def test_format_result_table_gives_a_pct_column_a_percent_sign():
    table = pd.DataFrame(
        {"plan": ["annual", "monthly"], "churn_pct": [0.835, None], "n": [5.0, 6.0]}
    )
    lines = format_result(table).splitlines()
    assert lines[2].split() == ["annual", "0.835%", "5"]
    assert lines[3].split() == ["monthly", "6"]  # an empty cell stays blank


def test_format_result_pct_column_of_booleans_gets_no_percent_sign():
    table = pd.DataFrame({"plan": ["a", "b"], "high_pct": [True, False]}, dtype=object)
    assert "%" not in format_result(table)


def test_format_result_leaves_a_list_cell_as_it_is():
    table = pd.DataFrame({"method": ["card", "paypal"], "ids": [[1, 2], [3]]})
    assert "[1, 2]" in format_result(table)


def test_format_result_table_of_100_rows_is_not_cut():
    table = pd.DataFrame({"day": range(100), "signups": range(100)})
    text = format_result(table)
    assert "Showing" not in text
    assert text.endswith("```") and len(text.splitlines()) == 100 + 3


def test_format_result_long_table_is_cut_at_100_rows():
    table = pd.DataFrame({"day": range(1234), "signups": range(1234)})
    lines = format_result(table).splitlines()
    # Code fence, header, 100 rows, code fence, then the note.
    assert len(lines) == 1 + 1 + 100 + 1 + 1
    assert lines[-3].split() == ["99", "99"]
    assert lines[-1] == "_Showing 100 of 1,234 rows._"


def test_format_result_wide_table_is_cut_to_fit_one_message():
    # 100 wide rows could pass Slack's message limit.
    table = pd.DataFrame({"name": ["x" * 200] * 100, "n": range(100)})
    text = format_result(table)
    lines = text.splitlines()
    assert len(text) < MAX_RESULT_CHARS + 100
    assert lines[0] == "```" and lines[-2] == "```"
    shown = len(lines) - 4  # fences, header and the note
    assert 0 < shown < 100
    assert lines[-1] == f"_Showing {shown} of 100 rows._"


def test_format_result_long_text_is_cut_to_fit_one_message():
    text = "\n".join(f"line {n}" for n in range(5000))
    result = format_result(text)
    assert len(result) <= MAX_RESULT_CHARS + 50
    assert result.endswith("\n_Cut to fit one message._")
    assert result.splitlines()[-2].startswith("line ")  # cut at a line end


def test_format_result_short_text_is_not_cut():
    text = "x" * MAX_RESULT_CHARS
    assert format_result(text) == text


@pytest.mark.parametrize(
    "result",
    [
        pd.DataFrame({"method": [], "revenue_usd": []}),
        # A SUM over a period with no rows gives NULL.
        pd.DataFrame({"revenue_usd": [None]}),
        pd.DataFrame({"method": [None, None], "revenue_usd": [np.nan, None]}),
        float("nan"),
        np.float64("nan"),
    ],
)
def test_format_result_no_data(result):
    assert format_result(result) == "No data for that period."


def test_format_result_some_empty_cells_are_data():
    table = pd.DataFrame({"method": ["card", None], "revenue_usd": [None, None]})
    assert format_result(table) != "No data for that period."


def test_answer_no_data_keeps_the_template():
    reply = format_answer("🔍", "Revenue in 2024.", float("nan"), ["t"], [], "abc123")
    lines = reply.splitlines()
    assert lines[1] == "I read this as: Revenue in 2024."
    assert lines[3] == "No data for that period."
    assert "*Based on:* `t`" in reply and "Question ID: abc123" in reply


def make_answer(label="🔍", assumptions=()):
    """Fill the answer template with made-up values."""
    return format_answer(
        label,
        "Total revenue in August 2026.",
        "revenue_usd: 1,234",
        ["public.payments"],
        list(assumptions),
        "abc123",
    )


def test_answer_template_top_to_bottom():
    assert make_answer(assumptions=["Revenue is cash collected."]).splitlines() == [
        "🔍 *Check before sharing:* the AI wrote this query from your question.",
        "I read this as: Total revenue in August 2026.",
        "",
        "revenue_usd: 1,234",
        "",
        "*Based on:* `public.payments`",
        "*Assumptions:*",
        "• Revenue is cash collected.",
        "_Data up to 2026-09-24 · Question ID: abc123_",
    ]


def test_answer_without_assumptions_has_no_assumptions_line():
    reply = make_answer()
    assert "Assumptions" not in reply
    assert reply.splitlines()[-1] == "_Data up to 2026-09-24 · Question ID: abc123_"


def test_result_blank_lines_are_trimmed_but_not_leading_spaces():
    reply = format_answer("🔍", "Q.", "\n  a  b\n 10  2\n\n\n\n", ["t"], [], "abc123")
    assert "\n\n  a  b\n 10  2\n\n*Based on:* `t`" in reply


@pytest.mark.parametrize(
    "label, line",
    [
        ("✅", "✅ *Verified:* from a checked, stored query."),
        # An unknown label is never shown as verified.
        ("?", "🔍 *Check before sharing:* the AI wrote this query from your question."),
    ],
)
def test_label_line(label, line):
    assert make_answer(label=label).splitlines()[0] == line


def test_rewritten_question_is_escaped():
    reply = format_answer("🔍", "Revenue <!channel>?", "1", ["t"], [], "abc123")
    assert "I read this as: Revenue &lt;!channel&gt;?" in reply


@pytest.mark.parametrize(
    "sql, message",
    [
        (
            "SELECT 1 FROM payments WHERE amount_usd < 5",
            "*Query:*\n```SELECT 1 FROM payments WHERE amount_usd &lt; 5```",
        ),
        # Backticks can't close the code block.
        ("SELECT ```1```", "*Query:*\n```SELECT 1```"),
        ("SELECT ````1 ``", "*Query:*\n```SELECT 1```"),
        # No query, no message.
        ("", None),
        ("``` ```", None),
    ],
)
def test_query_message(sql, message):
    assert format_query(sql) == message


def test_rewritten_question_stays_on_one_line():
    reply = format_answer("🔍", "Total revenue\nin  August.", "1", ["t"], [], "id")
    assert reply.splitlines()[1] == "I read this as: Total revenue in August."


def test_couldnt_answer():
    assert format_couldnt_answer("abc123") == (
        "I couldn't answer this. Try rephrasing, or ask the analytics team.\n"
        "_Question ID: abc123_"
    )
