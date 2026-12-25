"""Matching across wrapped lines, with document offsets kept valid."""

from __future__ import annotations

import re

_SINGLE_BREAK = re.compile(r"(?<=[^\n])\n(?=[^\n])")
# Shorter lines are more likely headings, list items, or table cells.
_WRAPPED_LINE_CHARS = 40


def join_wrapped_lines(text: str) -> str:
    """Replace each line break that only wraps a paragraph with a space.

    PDFs, emails, and plain text break lines at the page width, which can split
    "breach of / contract". Every character keeps its position. A break counts
    as a wrap when the next line continues in lowercase, or when the line above
    is long enough to have filled the page. Other breaks stay, so that a short
    line and its neighbour ("Security" above "Deposit" in a table) never form
    a phrase that the document does not contain.
    """
    line_start = 0

    def replace(match: re.Match[str]) -> str:
        nonlocal line_start
        at = match.start()
        line_start = max(line_start, text.rfind("\n", line_start, at) + 1)
        wrapped = text[at + 1].islower() or at - line_start >= _WRAPPED_LINE_CHARS
        line_start = at + 1
        return " " if wrapped else "\n"

    return _SINGLE_BREAK.sub(replace, text)
