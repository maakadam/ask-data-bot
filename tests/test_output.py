"""Tests of the Output templates. Offline; all values are made up."""

from ask_data_bot.output.formatter import (
    format_answer,
    format_couldnt_answer,
    format_query,
)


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


def test_verified_label():
    first = make_answer(label="✅").splitlines()[0]
    assert first == "✅ *Verified:* from a checked, stored query."


def test_unknown_label_is_never_shown_as_verified():
    assert make_answer(label="?").startswith("🔍 *Check before sharing:*")


def test_rewritten_question_is_escaped():
    reply = format_answer("🔍", "Revenue <!channel>?", "1", ["t"], [], "abc123")
    assert "I read this as: Revenue &lt;!channel&gt;?" in reply


def test_query_message():
    assert format_query("SELECT 1 FROM payments WHERE amount_usd < 5") == (
        "*Query:*\n```SELECT 1 FROM payments WHERE amount_usd &lt; 5```"
    )


def test_query_with_backticks_cannot_close_the_code_block():
    assert format_query("SELECT ```1```") == "*Query:*\n```SELECT 1```"
    assert format_query("SELECT ````1 ``") == "*Query:*\n```SELECT 1```"


def test_rewritten_question_stays_on_one_line():
    reply = format_answer("🔍", "Total revenue\nin  August.", "1", ["t"], [], "id")
    assert reply.splitlines()[1] == "I read this as: Total revenue in August."


def test_no_query_message_without_a_query():
    assert format_query("") is None
    assert format_query("``` ```") is None


def test_couldnt_answer():
    assert format_couldnt_answer("abc123") == (
        "I couldn't answer this. Try rephrasing, or ask the analytics team.\n"
        "_Question ID: abc123_"
    )
