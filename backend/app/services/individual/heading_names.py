"""Keep a document's headings out of the names that the language model finds in it.

The model reads "ARTICLE VI Conditions" as an organization, and "B. Negligence" as
a person. These rules look at the line that holds such a name.
"""

from __future__ import annotations

import re
from collections.abc import Callable

_ROMAN = r"[IVXLC]+"
# "ARTICLE VI", "Section 1.3", "Count I.", and "6.3" can only begin a heading or a clause.
_CLEAR_LABEL = (
    rf"(?:(?:article|section|part|chapter|title|count|claim|rule)\s+(?:\d+(?:\.\d+)*[A-Za-z]?|{_ROMAN}|[A-Z])"
    r"|\d{1,3}(?:\.\d{1,3})+)(?=[.:)\s])[.:)]?[^\S\n]+"
)
# "1.", "II.", and "B." can also begin a list of people, and "B." can be an initial.
_OTHER_LABEL = rf"[(\[]?(\d{{1,3}}|{_ROMAN}|[A-Z])[.)\]]+[^\S\n]+"
_LINE_START = r"[>\s\"\u201c]*"
_CLEAR = re.compile(_LINE_START + _CLEAR_LABEL, re.IGNORECASE)
_OTHER = re.compile(_LINE_START + _OTHER_LABEL)
_NOTE = re.compile(r"\d{1,3}[^\S\n]+(?=The\s)")  # A footnote: "4 The Court assumes …"
_TITLE_END = re.compile(r"[^\S\n]*(?:[.:](?:\s|$)|\n|$)")
_LONGEST_HEADING = 100
_SHORT_HEADING = 60  # Shorter than a line of a paragraph that a PDF or an email wraps.
_FIRST_WORDS = {"please", "yes", "no", "correct", "okay", "right", "sure"}
_LONGEST_ACRONYM = 5  # "IBM" and "NASA" are names, and "BACKGROUND" is a heading.
_VALUES = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100}


class Headings:
    """The outline of one document, and the words that it uses as plain words."""

    def __init__(self, text: str, is_organization: Callable[[str], object]) -> None:
        self._text = text
        self._is_organization = is_organization
        self._labels = {match[1] for match in re.finditer(rf"(?m)^{_LINE_START}{_OTHER_LABEL}", text)}
        self._roman_values = {_value(label) for label in self._labels if set(label) <= set(_VALUES)}
        self._is_transcript = {"Q", "A"} <= self._labels
        self._plain_words = set(re.findall(r"\b[a-z]{4,}\b", text))

    def trim(self, start: int, end: int, kind: str) -> tuple[int, int] | None:
        """The part of a name that is no heading. None if nothing is left."""
        text = self._text
        # A heading ends with its line, so a name that runs on from one is two things.
        while (cut := text.find("\n", start, end)) >= 0:
            below = cut + 1
            if not (self._is_heading_line(cut) or self._label(below)):
                break  # A name that wraps.
            upper = self.trim(start, cut, kind)
            if upper and (" " in text[slice(*upper)] or not self._is_heading_line(cut)):
                return upper
            title = text[self._line(cut):cut]
            lower = text[below:end].strip()
            if not lower or " " not in lower and (lower.isupper() or lower.lower() in title.lower()):
                return None
            start = below
        while start < end and text[start].isspace():
            start += 1
        while start < end and text[end - 1].isspace():
            end -= 1

        label = self._label(start)
        if label is None:
            note = _NOTE.match(text, start, end) if not text[self._line(start):start].strip() else None
            return (note.end(), end) if note else (start, end) if start < end else None
        if start < label.end():  # The name took the label, or a part of it, along.
            start = label.end()
        if start >= end:
            return None
        if self._is_transcript and label[0].strip() in ("Q.", "A."):
            # The model takes the first word of an answer for a surname: "Q. Please state …"
            word = text[start:end].lower()
            return None if word in self._plain_words or word in _FIRST_WORDS else (start, end)
        return None if self._is_title(label, start, end, kind) else (start, end)

    def _label(self, place: int) -> re.Match[str] | None:
        """The outline label of the line that holds *place*."""
        line = self._line(place)
        limit = self._line_end(line)
        label = _CLEAR.match(self._text, line, limit)
        if label is None:
            label = _OTHER.match(self._text, line, limit)
            if label is not None and not self._is_in_order(label[1]):
                return None
        return label

    def _is_heading_line(self, line_end: int) -> bool:
        """Whether the line that ends at *line_end* is a heading, and not the start of a wrapped paragraph."""
        label = self._label(line_end)
        return label is not None and line_end - label.start() <= _SHORT_HEADING and ". " not in self._text[label.end():line_end]

    def _is_in_order(self, label: str) -> bool:
        """Whether the label before or after this one begins a line too. An initial has none."""
        if label.isdigit() or self._is_transcript and label in "QA":
            return True
        if set(label) <= set(_VALUES) and {_value(label) - 1, _value(label) + 1} & self._roman_values:
            return True
        return len(label) == 1 and not {chr(ord(label) - 1), chr(ord(label) + 1)}.isdisjoint(self._labels)

    def _is_title(self, label: re.Match[str], start: int, end: int, kind: str) -> bool:
        """Whether the words from *start* to *end* are a heading's title and no name in it."""
        text = self._text
        if start != label.end() or kind in ("GPE", "LOC"):
            return False
        words = text[start:end]
        line_end = self._line_end(start)
        clear = label.re is _CLEAR
        longest = _LONGEST_HEADING if clear else _SHORT_HEADING
        whole_line = line_end - label.start() <= longest and text[line_end - 1] not in ".;,"
        if not (_TITLE_END.match(text, end) or whole_line) or self._is_organization(words):
            return False
        if " " not in words and words.isupper() and len(words) > _LONGEST_ACRONYM:
            return True
        long_words = re.findall(r"[a-z]{4,}", words.lower())
        if clear:  # "9.1 Jane Roe" lists a director. The text of a clause uses a word of its title.
            return not self._plain_words.isdisjoint(long_words)
        # Every word, because "Mark Young" and "Wells Fargo" each hold a plain one.
        return bool(long_words) and self._plain_words.issuperset(long_words)

    def _line(self, place: int) -> int:
        """Where the line of *place* starts. No heading is so long that a farther start matters."""
        nearest = max(0, place - 2 * _LONGEST_HEADING)
        found = self._text.rfind("\n", nearest, place)
        return found + 1 if found >= 0 else nearest

    def _line_end(self, place: int) -> int:
        farthest = place + 4 * _LONGEST_HEADING
        end = self._text.find("\n", place, farthest)
        return end if end >= 0 else min(farthest, len(self._text))


def _value(roman: str) -> int:
    numbers = [_VALUES[letter] for letter in roman]
    return sum(-a if a < b else a for a, b in zip(numbers, [*numbers[1:], 0]))
