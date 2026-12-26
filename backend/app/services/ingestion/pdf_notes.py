"""Tell a PDF page's footnotes, and the raised marks that cite them, from its body.

A PDF holds no notes, only text at a height and in a size. A mark is small and
raised. Its note begins lower on the page with the same number.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

# Stands before the first line of a page's notes until the pages are joined. Unicode
# reserves it for a program's own use, so no document holds it.
NOTES_START = "\ufdd0"

_MARKS = re.compile(r"\s*(?:\d{1,3}(?:\s*,\s*\d{1,3})*|[*\u2020\u2021\u00a7]{1,3})\s*")
_LABEL = re.compile(r"\s*(\d{1,3}|[*\u2020\u2021\u00a7]{1,3})(?:[.)]?\s+(?=\S)|\s*$|(?=[A-Z\u201c\"(]))")
_CLOSED = tuple(".,;:!?\"\u201d\u2019")
_ENDED = tuple(".!?\"\u201d\u2019)]")


@dataclass
class Piece:
    """Text that the page draws in one go."""

    text: str
    size: float
    height: float | None  # None until it is known, which it is before set_notes_apart.


@dataclass
class _Line:
    pieces: list[Piece] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "".join(piece.text for piece in self.pieces)

    @property
    def size(self) -> float:
        """The size of most of its letters."""
        sizes = Counter()
        for piece in self.pieces:
            sizes[piece.size] += len(piece.text.strip())
        return sizes.most_common(1)[0][0] if sizes else 0.0

    @property
    def height(self) -> float:
        """The height of its largest letters, because a raised one tells nothing."""
        shown = [piece for piece in self.pieces if piece.text.strip()]
        return max(shown, key=lambda piece: piece.size).height if shown else 0.0


def set_notes_apart(pages: list[list[Piece]]) -> list[str]:
    """The text of each page without its note marks, and with NOTES_START before its notes."""
    sizes = Counter()
    for pieces in pages:
        for piece in pieces:
            sizes[piece.size] += len(piece.text.strip())
    body = sizes.most_common(1)[0][0] if sizes else 0.0

    texts: list[str] = []
    note_size = 0.0  # Known once a page has shown small notes.
    unfinished = False  # Whether the last page's notes stop in mid-sentence.
    for pieces in pages:
        lines = _lines(pieces)
        marks = _find_marks(lines)
        start, labels = _find_notes(lines, marks, body)
        if start is not None and lines[start].size < body * 0.95:
            note_size = lines[start].size
        if note_size and (start is not None or unfinished):
            start = _with_continued_note(lines, start, note_size)
        first = lines[start] if start is not None else None
        lines = _without_marks(lines, marks, labels)
        if first is None:
            unfinished = False
        else:
            start = next(index for index, line in enumerate(lines) if line is first)
            notes = [line for line in lines[start:] if line.text.strip()]
            small = [line for line in notes if line.size == note_size]
            unfinished = bool(small) and not small[-1].text.rstrip().endswith(_ENDED)
            lines[start].pieces.insert(0, Piece(NOTES_START, 0.0, 0.0))
            _join_labels(lines, start)
        texts.append("\n".join(line.text for line in lines))
    return texts


def _lines(pieces: list[Piece]) -> list[_Line]:
    lines = [_Line()]
    for piece in pieces:
        first, *others = piece.text.replace(NOTES_START, "").split("\n")
        lines[-1].pieces.append(Piece(first, piece.size, piece.height))
        lines.extend(_Line([Piece(text, piece.size, piece.height)]) for text in others)
    return lines


def _find_marks(lines: list[_Line]) -> list[tuple[_Line, Piece, Piece]]:
    """Each small raised number, with its line and the text it stands beside."""
    marks = []
    before: Piece | None = None
    for line in lines:
        for piece in line.pieces:
            if not piece.text.strip():
                continue
            if (
                # Text that runs sideways has no size here, and its height tells nothing.
                before is not None and _MARKS.fullmatch(piece.text) and 0 < piece.size <= before.size * 0.85
                and 0.1 * before.size <= piece.height - before.height <= before.size
            ):
                marks.append((line, piece, before))
            else:
                before = piece
    return marks


def _numbers(mark: Piece) -> list[str]:
    return re.findall(r"\d+|[^\s\d,]+", mark.text)


def _find_notes(lines: list[_Line], marks: list[tuple[_Line, Piece, Piece]], body: float) -> tuple[int | None, set[str]]:
    """The line where the page's notes begin, and the numbers of the notes found."""
    cited = [(number, before.height) for _, mark, before in marks for number in _numbers(mark)]
    if not cited:
        return None, set()
    raised = {id(mark) for _, mark, _ in marks}
    labels: list[tuple[int, str]] = []
    for index, line in enumerate(lines):
        shown = [piece for piece in line.pieces if piece.text.strip()]
        if shown and id(shown[0]) not in raised and (label := _LABEL.match(line.text)):
            labels.append((index, label[1]))
    (first, height), *rest = cited
    height = min(height, *(line.height for line in {id(line): line for line, _, _ in marks}.values()))
    # The last such line, because a list in the body can hold the same number.
    start = next((
        index for index, label in reversed(labels) if label == first and lines[index].height < height
    ), None)
    if start is None:
        return None, set()
    found = {first}
    later = iter([label for index, label in labels if index > start])
    for number, _ in rest:
        if number not in found and number not in later:  # "in" reads on to the number.
            break
        found.add(number)
    if lines[start].size >= body * 0.95 and found != {number for number, _ in cited}:
        return None, set()  # In the body's own size, only a full set of notes is proof enough.
    return start, found


def _with_continued_note(lines: list[_Line], start: int | None, size: float) -> int | None:
    """Move *start* up over a note that the page before began, or find such a note."""
    if start is None:
        shown = [index for index, line in enumerate(lines) if line.text.strip()]
        # Up to three lines of a footer can stand below it.
        start = next((index + 1 for index in reversed(shown[-4:]) if lines[index].size == size), None)
        if start is None:
            return None
    place = start
    while place and (lines[place - 1].size == size or not lines[place - 1].text.strip()):
        place -= 1
    while place < start and not lines[place].text.strip():
        place += 1
    return place if place < len(lines) and lines[place].size == size or place == start < len(lines) else None


def _without_marks(lines: list[_Line], marks: list[tuple[_Line, Piece, Piece]], notes: set[str]) -> list[_Line]:
    """Take out each mark that a note answers, or that follows a sentence's punctuation."""
    dropped = {
        id(mark): before for _, mark, before in marks
        if notes.issuperset(_numbers(mark)) or before.text.rstrip().endswith(_CLOSED)  # "10 m2" keeps its exponent.
    }
    kept: list[_Line] = []
    level: float | None = None  # The height of a line that a high mark has cut in two.
    for line in lines:
        after = " "
        for piece in reversed(line.pieces):
            if before := dropped.get(id(piece)):
                spaced = piece.text != piece.text.strip() and not (before.text[-1:].isspace() or after[:1].isspace())
                piece.text = " " if spaced else ""
            after = piece.text or after
        marked = next((dropped[id(piece)] for piece in line.pieces if id(piece) in dropped), None)
        if kept and marked is not None and not line.text.strip():
            level = marked.height
        elif level is not None and line.text.strip() and abs(line.height - level) < 1:
            kept[-1].pieces += [Piece(" ", 0.0, 0.0), *line.pieces]
            level = None
        else:
            kept.append(line)
            level = None
    return kept


def _join_labels(lines: list[_Line], start: int) -> None:
    """Put a note's raised number back on the line of its text."""
    index = start
    while index + 1 < len(lines):
        line, after = lines[index], lines[index + 1]
        shown = [piece for piece in line.pieces if piece.text.strip(f" {NOTES_START}")]
        if (
            len(shown) == 1 and _MARKS.fullmatch(shown[0].text) and after.text.strip()
            and 0 < shown[0].height - after.height < after.size
        ):
            line.pieces += [Piece(" ", 0.0, 0.0), *after.pieces]
            del lines[index + 1]
        index += 1
