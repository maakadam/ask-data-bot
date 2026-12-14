"""Slack blocks for a reply: its text cut into section blocks.

The text itself comes from ``formatter.py``; this only wraps it, so the
wording is the same with or without blocks.
"""

# Slack refuses a section block whose text is longer than this.
MAX_SECTION_CHARS = 3000

FENCE = "```"

# Room for closing a code block at the end of a section ("\n```") and
# opening it again at the start of the next ("```\n").
FENCE_ROOM = 2 * (len(FENCE) + 1)


def split_line(line: str, size: int) -> list[str]:
    """Cut one line into pieces of at most ``size`` characters."""
    return [line[start : start + size] for start in range(0, len(line), size)] or [""]


def to_blocks(text: str) -> list[dict]:
    """Cut a reply into mrkdwn section blocks of at most 3,000 characters.

    The text is cut at line ends; a longer line is cut by characters. A code
    block cut between two sections is closed at the end of the first and
    opened again at the start of the next, so each section shows correctly.

    Parameters
    ----------
    text : str
        The reply, in Slack markdown.

    Returns
    -------
    list of dict
        Section blocks; sections with only blank lines are left out.
    """
    limit = MAX_SECTION_CHARS - FENCE_ROOM
    sections = []
    lines = []
    length = 0
    in_code = False
    for line in text.split("\n"):
        for piece in split_line(line, limit):
            # A fence that closes the code block always fits: room is kept for it.
            closes = in_code and piece == FENCE
            if lines and not closes and length + 1 + len(piece) > limit:
                if in_code and lines[-1] == FENCE:
                    # The block opened on the last line: open it in the next section.
                    lines.pop()
                elif in_code:
                    lines.append(FENCE)
                sections.append("\n".join(lines))
                lines = [FENCE] if in_code else []
                length = len(FENCE) if in_code else 0
            length += len(piece) + (1 if lines else 0)
            lines.append(piece)
            # An odd number of fences opens or closes a code block.
            if piece.count(FENCE) % 2:
                in_code = not in_code
    sections.append("\n".join(lines))
    return [
        {"type": "section", "text": {"type": "mrkdwn", "text": section}}
        for section in sections
        if section.strip()
    ]
