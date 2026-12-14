"""Section blocks for Slack, from the reply text. Offline, made-up data."""

import pandas as pd

from ask_data_bot.output.blocks import MAX_SECTION_CHARS, to_blocks
from ask_data_bot.output.formatter import format_result


def texts(blocks):
    """Return the text of each section block."""
    assert all(block["type"] == "section" for block in blocks)
    assert all(block["text"]["type"] == "mrkdwn" for block in blocks)
    return [block["text"]["text"] for block in blocks]


def test_short_reply_is_one_section_unchanged():
    """A short reply is one section holding exactly the text."""
    text = "✅ *Verified:* from a checked, stored query.\n\nrevenue_usd: 97,036"
    assert texts(to_blocks(text)) == [text]


def test_long_table_is_split_with_each_code_block_closed():
    """A long table goes into several sections, each a whole code block."""
    values = [123456.78] * 100
    table = pd.DataFrame(
        {"day": range(100), "web_usd": values, "ios_usd": values, "android_usd": values}
    )
    text = "I read this as: revenue per day\n\n" + format_result(table) + "\n\nDone."
    assert len(text) > MAX_SECTION_CHARS
    sections = texts(to_blocks(text))
    assert len(sections) > 1
    for section in sections:
        assert len(section) <= MAX_SECTION_CHARS
        # Each section opens and closes its own code blocks.
        assert section.count("```") % 2 == 0
    # No line is lost or changed, apart from the added fences.
    added = "\n".join(sections).split("\n")
    assert [line for line in added if line != "```"] == [
        line for line in text.split("\n") if line != "```"
    ]


def test_cut_at_a_fence_leaves_no_empty_code_block():
    """A cut just before a closing fence or just after an opening one adds no empty block."""
    before_close = "```\n" + "r" * 2986 + "\n```\nnext"
    after_open = "a" * 2985 + "\n```\nrow\n```"
    for text in (before_close, after_open):
        sections = texts(to_blocks(text))
        for section in sections:
            assert len(section) <= MAX_SECTION_CHARS
            assert "```\n```" not in section
            assert section.count("```") % 2 == 0
    assert texts(to_blocks(before_close))[-1] == "next"
    assert texts(to_blocks(after_open))[-1] == "```\nrow\n```"


def test_very_long_line_is_cut_by_characters():
    """One line longer than a section is cut into pieces that fit."""
    text = "x" * (2 * MAX_SECTION_CHARS + 10)
    sections = texts(to_blocks(text))
    assert all(len(section) <= MAX_SECTION_CHARS for section in sections)
    assert "".join(sections) == text


def test_blank_sections_are_left_out():
    """Slack refuses a section with no text, so blank ones are dropped."""
    assert to_blocks("") == []
    assert to_blocks("\n\n") == []
