"""Take the margin numbers off the lines of a transcript or a pleading.

A court reporter numbers every line of a page from 1, so "breach of" ends one line
and "14 contract" begins the next. No reader takes that number for a word.
"""

from __future__ import annotations

import re
from collections import Counter

_NUMBERED = re.compile(r"[^\S\n]*(\d{1,2})(?:[^\S\n]+(?=\S)|[^\S\n]*$)")
_CONTINUES = re.compile(r"[a-z]")
_GOES_ON = re.compile(r"[^\W\d_][,\u2019']?\s*$")  # A table's row often ends with an amount.
_FULL_PAGE = 20  # Transcripts have 24 or 25 lines to a page, and pleadings 25 to 28.
_LONGEST_PAGE = 45  # A longer count is a table or a list.
_HEADER_LINES = 4  # As many can stand above and below the numbered lines.
_WRAPPED_LINE = 25  # A shorter line is an item of a list.


def strip_line_numbers(pages: list[str]) -> list[str]:
    """The *pages* without margin numbers. They come back as they are unless a full page is numbered."""
    split = [page.split("\n") for page in pages]
    runs = [_runs(lines) for lines in split]
    columns = _take_columns(split, runs)
    if not any(_is_margin(lines, run) for lines, found in zip(split, runs, strict=True) for run in found):
        return ["\n".join(lines) for lines in split] if columns else pages
    for lines, found in zip(split, runs, strict=True):
        filled = sum(bool(line.strip()) for line in lines)
        for run in found:
            # The last page can be short. A short count amid other lines is a list on an exhibit.
            alone = len(pages) == 1 or filled - len(run) <= _HEADER_LINES
            if len(run) <= _LONGEST_PAGE and (len(run) >= _FULL_PAGE or alone and len(run) >= 3):
                for index in run:
                    lines[index] = lines[index][_NUMBERED.match(lines[index]).end():]
    return ["\n".join(lines) for lines in split]


def _take_columns(split: list[list[str]], runs: list[list[list[int]]]) -> bool:
    """Take out the column of bare numbers that pleading paper prints beside the text of every page."""
    columns = [
        [run for run in found if _FULL_PAGE <= len(run) <= _LONGEST_PAGE and all(lines[i].strip().isdigit() for i in run)]
        for lines, found in zip(split, runs, strict=True)
    ]
    lengths = [{len(run) for run in found} for found in columns]
    seen = Counter(length for page in lengths for length in page)
    taken = False
    for index, found in enumerate(columns):
        gone = {i for run in found if seen[len(run)] > 1 for i in run}  # One page alone can hold a list.
        if gone:
            split[index] = [line for i, line in enumerate(split[index]) if i not in gone]
            runs[index] = _runs(split[index])
            taken = True
    return taken


def _runs(lines: list[str]) -> list[list[int]]:
    """Each stretch of lines that count 1, 2, 3, … with nothing but blank lines between."""
    runs: list[list[int]] = []
    count = 0  # The last number of the open stretch, or 0.
    for index, line in enumerate(lines):
        if not line.strip():
            continue
        match = _NUMBERED.match(line)
        number = int(match[1]) if match else 0
        if count and number == count + 1:
            runs[-1].append(index)
            count = number
        elif number == 1:
            runs.append([index])
            count = 1
        else:
            count = 0
    return runs


def _is_margin(lines: list[str], run: list[int]) -> bool:
    """Whether a sentence runs through the numbered lines, as it never does through a table's rows."""
    if not _FULL_PAGE <= len(run) <= _LONGEST_PAGE:
        return False
    going_on = sum(
        len(lines[above].strip()) >= _WRAPPED_LINE and bool(_GOES_ON.search(lines[above]))
        and bool(_CONTINUES.match(lines[index], _NUMBERED.match(lines[index]).end()))
        for above, index in zip(run, run[1:])
    )
    return going_on >= len(run) / 5
