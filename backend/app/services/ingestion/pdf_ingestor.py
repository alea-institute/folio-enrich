from __future__ import annotations

import logging
import re

from app.models.document import DocumentInput, TextElement
from app.services.ingestion.base import IngestorBase
from app.services.ingestion.line_numbers import strip_line_numbers
from app.services.ingestion.pdf_notes import NOTES_START, Piece, set_notes_apart

logger = logging.getLogger(__name__)

# PDF text extraction uses pypdf (pure-Python, BSD). PyMuPDF was removed to keep
# folio-enrich cleanly MIT-compatible (PyMuPDF is AGPL-3.0). See THIRD-PARTY.md.


# The next word stays unconsumed, so it can itself end in a hyphen ("inter-/nation-/al").
_LINE_END_HYPHEN = re.compile(r"(?<!\w)(\w+)-\n(?=(\w+))")
_NUMBER_LINE = re.compile(r"[ \t]*(\d+)[ \t]*")
_PLEADING_LINES = 20
# "Page 3 of 12", "3 of 12", and "- 3 -".
_PAGE_COUNT_LINE = re.compile(
    r"[ \t]*(?:page[ \t]+(\d+)(?:[ \t]+of[ \t]+\d+)?|(\d+)[ \t]+of[ \t]+\d+|[-\u2013\u2014][ \t]*(\d+)[ \t]*[-\u2013\u2014])[ \t]*",
    re.IGNORECASE,
)


def _rejoin_hyphen(match: re.Match[str]) -> str:
    """Drop a line-end hyphen only where it splits one word.

    "agree-/ment" and "DEFEN-/DANT" lose it. "10b-/5", "100-/105", and
    "Smith-/Jones" keep it, because there the hyphen belongs to the text.
    """
    before, after = match.groups()
    split_word = before[-1].isalpha() and after[0].islower()
    split_capitals = before.isalpha() and after.isalpha() and before.isupper() and after.isupper()
    return before if split_word or split_capitals else f"{before}-"


def _edge_numbers(lines: list[str]) -> dict[int, int]:
    """Map line index to value for a bare number on a page's first or last line."""
    filled = [i for i, line in enumerate(lines) if line.strip()]
    if len(filled) < 2:  # A number can be the entire content of a page.
        return {}
    found = (
        (i, _NUMBER_LINE.fullmatch(lines[i]) or _PAGE_COUNT_LINE.fullmatch(lines[i])) for i in (filled[0], filled[-1])
    )
    return {i: int(next(filter(None, match.groups()))) for i, match in found if match}


def _pleading_numbers(lines: list[str]) -> set[int]:
    """Return the margin line numbers (1, 2, 3, ...) of pleading paper."""
    run: list[int] = []
    for i, line in enumerate(lines):
        match = _NUMBER_LINE.fullmatch(line)
        if match and int(match[1]) == len(run) + 1:
            run.append(i)
    return set(run) if len(run) >= _PLEADING_LINES else set()


def _pages_in_step(offsets: dict[int, set[int]], page: int, offset: int) -> int:
    """Count consecutive pages around *page* whose edge numbers share *offset*, up to 3."""
    count = 1
    for step in (-1, 1):
        neighbor = page + step
        while count < 3 and offset in offsets.get(neighbor, ()):
            count += 1
            neighbor += step
    return count


def join_text_pages(pages: list[str]) -> str:
    """Join the pages of a text file as a PDF's, without the numbers and headers that cut a sentence."""
    return _join_pages(_strip_page_furniture(list(enumerate(pages, start=1))))


def _strip_page_furniture(pages: list[tuple[int, str]]) -> list[tuple[int, str]]:
    """Remove page numbers and pleading line numbers, and no other number.

    An edge number counts as a page number when it equals the physical page or
    advances in step with the next or previous page's edge number. A lone figure,
    such as a table's total, stays. A number that reads as a year needs three
    pages in step, because "2023" and "2024" head consecutive statements.
    """
    split = [(page, text.split("\n")) for page, text in pages]
    pleading = [_pleading_numbers(lines) for _, lines in split]
    edges = [
        _edge_numbers(["" if i in skip else line for i, line in enumerate(lines)])
        for (_, lines), skip in zip(split, pleading, strict=True)
    ]
    offsets = {
        page: {value - page for value in found.values()}
        for (page, _), found in zip(split, edges, strict=True)
    }
    stripped = []
    for (page, lines), skip, found in zip(split, pleading, edges, strict=True):
        numbers = {
            i for i, value in found.items()
            if value == page
            or _pages_in_step(offsets, page, value - page) >= (3 if 1900 <= value <= 2099 else 2)
        }
        kept = [line for i, line in enumerate(lines) if i not in skip | numbers]
        stripped.append((page, "\n".join(kept)))
    return stripped


_EDGE_LINES = 4
_LIST_MARK = re.compile(r"[(\[]?(?:\d{1,3}(?:\.\d+)*|[a-zA-Z]|[ivxIVX]+)[.)\]]\s|\d+(?:\.\d+)+\s|[-*\u2022]\s")
_FULL_LINE = 40


def _same_line(line: str, page: int, other: str, other_page: int) -> bool:
    """Whether two pages carry the same header or footer. Its page number may advance."""
    first, second = re.split(r"(\d+)", line.strip()), re.split(r"(\d+)", other.strip())
    return len(first) == len(second) and all(
        a == b or (a.isdigit() and b.isdigit() and int(a) - page == int(b) - other_page)
        for a, b in zip(first, second, strict=True)
    )


def _repeated_edge(pages: list[tuple[int, list[str]]], index: int, step: int) -> int:
    """How many lines at a page's top (*step* 1) or bottom (-1) a page nearby repeats."""
    page, lines = pages[index]
    near = [pages[i] for i in (index - 2, index - 1, index + 1, index + 2) if 0 <= i < len(pages)]
    count = 0
    for line in lines[::step][:_EDGE_LINES]:
        if not any(
            len(other) > count and _same_line(line, page, other[::step][count], other_page) for other_page, other in near
        ):
            break
        count += 1
    return count if count < len(lines) else 0


# "477 U.S." or "28 U.S.C. §" at a page's end, and its number on the next page. The dot ends no sentence.
_CUT_CITATIONS = [
    (
        re.compile(
            r"\b\d{1,4}\s+(?:[A-Z][A-Za-z'\u2019]*\.(?:\d(?:d|th))?\s?){1,6}(?:\d(?:d|th))?$"
            r"|\bFed\.\s?R\.\s?(?:Civ\.\s?P|Crim\.\s?P|App\.\s?P|Bankr\.\s?P|Evid)\.$|\bStat\.$|[\u00a7\u00b6]$"
        ),
        # "12. The plaintiff" begins a paragraph.
        re.compile(r"(?:\u00a7+\s*)?\d+(?!\d|[.)]\s+[A-Z])"),
    ),
    (re.compile(r"\w[.,]?\s+vs?\.$"), re.compile(r"[A-Z][\w.'\u2019]*[\s,]")),
]


def _runs_on(last: str, first: str) -> bool:
    """Whether the sentence of a page's *last* line goes on in the next page's *first* line."""
    last, first = last.rstrip(), first.lstrip()
    if any(ends.search(last[-_FULL_LINE:]) and begins.match(first) for ends, begins in _CUT_CITATIONS):
        return True
    if _LIST_MARK.match(first) or not re.search(r"[^\W\d]+\W", last):  # A page number or one word is no sentence.
        return False
    if first[:1].islower():
        return True
    ended = last.rstrip("\"'\u201d\u2019)]")[-1:] in tuple(".!?:;")
    return not ended and len(last) >= _FULL_LINE and (last.isupper() or not first.isupper())


def _join_pages(pages: list[tuple[int, str]]) -> str:
    """Put a blank line between two pages, unless a sentence runs from one to the other.

    There the header and footer between its two halves are left out. Elsewhere they stay.
    Footnotes between the halves move below the text of the page where the sentence ends.
    """
    split = [(page, [line for line in text.split("\n") if line.strip()]) for page, text in pages]
    texts = [text for _, text in pages]
    separators = [""]
    moved = ""  # Notes that wait for the end of the sentence.
    for index in range(1, len(pages)):
        before, after = split[index - 1][1], split[index][1]
        separators.append("\n\n")
        joined = False
        if before and after:  # An unread page can hold the rest of the sentence.
            footer, header = _repeated_edge(split, index - 1, -1), _repeated_edge(split, index, 1)
            body = next((i for i, line in enumerate(before) if line.startswith(NOTES_START)), len(before) - footer)
            # A page of nothing but its header, footer, and notes has no sentence to join.
            joined = (
                _repeated_edge(split, index - 1, 1) < body
                and header + _repeated_edge(split, index, -1) < len(after)
                and not after[header].startswith(NOTES_START) and _runs_on(before[body - 1], after[header])
            )
        if joined:
            separators[index] = "\n"
            text, start, notes = _without_edge(texts[index - 1], footer, -1).rstrip().partition(NOTES_START)
            texts[index - 1] = text.rstrip()
            moved = "\n".join(filter(None, [moved, notes and start + notes]))
            texts[index] = _without_edge(texts[index], header, 1).lstrip()
        else:
            texts[index - 1] = _with_notes(texts[index - 1], moved, split, index - 1)
            moved = ""
    texts[-1:] = [_with_notes(text, moved, split, len(pages) - 1) for text in texts[-1:]]
    return "".join(part for pair in zip(separators, texts, strict=True) for part in pair).replace(NOTES_START, "")


def _with_notes(text: str, notes: str, pages: list[tuple[int, list[str]]], index: int) -> str:
    """Put an earlier page's *notes* below a page's text and above its own notes or footer."""
    if not notes:
        return text
    body, start, own = text.partition(NOTES_START)
    if not start and (footer := _repeated_edge(pages, index, -1)):
        body = _without_edge(text, footer, -1)
        own = text[len(body):].lstrip("\n")
    return "\n".join(filter(None, [body.rstrip(), notes, start + own]))


def _without_edge(text: str, count: int, step: int) -> str:
    """Take *count* lines off the top (*step* 1) or the bottom (-1), and the blank lines around them."""
    lines = text.split("\n")[::step]
    while count or not lines[0].strip():
        count -= bool(lines.pop(0).strip())
    return "\n".join(lines[::step])


def _holds_image(resources, seen: set[int]) -> bool:
    """Whether a page's resources hold a picture, also one inside a form."""
    resources = resources.get_object() if resources is not None else {}
    objects = resources.get("/XObject")
    for item in (objects.get_object() if objects is not None else {}).values():
        item = item.get_object()
        if id(item) in seen:
            continue
        seen.add(id(item))
        if item.get("/Subtype") == "/Image" or _holds_image(item.get("/Resources"), seen):
            return True
    return False


def _page_list(pages: list[int]) -> str:
    """Write [2, 3, 4, 7] as "2-4 and 7"."""
    runs: list[list[int]] = []
    for page in pages:
        if runs and page == runs[-1][-1] + 1:
            runs[-1][1:] = [page]
        else:
            runs.append([page])
    names = [str(run[0]) if len(run) == 1 else f"{run[0]}\N{EN DASH}{run[1]}" for run in runs]
    return " and ".join(filter(None, [", ".join(names[:-1]), names[-1]]))


def _scanned_notice(pages: list[int], total: int, gave: str = "gave no text") -> str:
    one = len(pages) == 1
    return (
        f"{'Page' if one else 'Pages'} {_page_list(pages)} of {total} {gave}. "
        f"{'It holds an image' if one else 'They hold images'} and may need text recognition (OCR)."
    )


# Court stamps, Bates numbers, and "CONFIDENTIAL" together stay below this many words.
_STAMP_WORDS = 40


def _is_stamped_scan(page) -> bool:
    """Whether one image, or its strips, fills over half the page and nobody has read it yet.

    Text recognition writes its words invisibly over the image, so a page that
    holds invisible text has been read already, however few words it has.
    """
    from pypdf.generic import ContentStream

    covered = 0.0
    was_read = False
    forms: set[int] = set()  # Each form counts once: a broken file can hold itself.

    def walk(content, resources, matrix: list[float]) -> None:
        nonlocal covered, was_read
        objects = resources.get_object().get("/XObject") if resources is not None else None
        objects = objects.get_object() if objects is not None else {}
        saved = []
        for operands, operator in ContentStream(content, page.pdf).operations:
            if operator == b"q":
                saved.append(matrix)
            elif operator == b"Q" and saved:
                matrix = saved.pop()
            elif operator == b"cm":
                matrix = _times([float(value) for value in operands], matrix)
            elif operator == b"Tr":
                was_read = was_read or operands[0] == 3
            elif operator == b"INLINE IMAGE":
                covered += abs(matrix[0] * matrix[3] - matrix[1] * matrix[2])
            elif operator == b"Do" and operands[0] in objects:
                item = objects[operands[0]].get_object()
                if item.get("/Subtype") == "/Image":
                    covered += abs(matrix[0] * matrix[3] - matrix[1] * matrix[2])
                elif id(item) not in forms:
                    forms.add(id(item))
                    inner = [float(value) for value in item.get("/Matrix", (1, 0, 0, 1, 0, 0))]
                    walk(item, item.get("/Resources", resources), _times(inner, matrix))

    # Reading a drawing's operators takes long, and most drawings hold no picture.
    if not _holds_image(page.get("/Resources"), set()) and not _holds_inline_image(page):
        return False
    if page.get_contents() is not None:
        walk(page.get_contents(), page.get("/Resources"), [1.0, 0.0, 0.0, 1.0, 0.0, 0.0])
    return not was_read and covered > float(page.cropbox.width * page.cropbox.height) / 2


def _holds_inline_image(page) -> bool:
    """Whether the page's own content, or a form it can draw, may hold a picture written in place."""
    seen: set[int] = set()

    def forms(resources):
        objects = resources.get_object().get("/XObject") if resources is not None else None
        for item in (objects.get_object() if objects is not None else {}).values():
            item = item.get_object()
            if item.get("/Subtype") == "/Form" and id(item) not in seen:
                seen.add(id(item))
                yield item
                yield from forms(item.get("/Resources"))

    streams = [page.get_contents(), *forms(page.get("/Resources"))]
    return any(re.search(rb"\bBI\b", stream.get_data()) for stream in streams if stream is not None)


def _times(first: list[float], second: list[float]) -> list[float]:
    """Multiply two PDF matrices: *first* applies before *second*."""
    a, b, c, d, e, f = first
    g, h, i, j, k, m = second
    return [a * g + b * i, a * h + b * j, c * g + d * i, c * h + d * j, e * g + f * i + k, e * h + f * j + m]


class PDFIngestor(IngestorBase):
    def _get_pdf_bytes(self, doc: DocumentInput) -> bytes:
        """Decode base64 content to raw PDF bytes."""
        import base64

        return base64.b64decode(doc.content)

    # -- pypdf backend ----------------------------------------------------

    def _extract_pages_pypdf(self, doc: DocumentInput) -> list[tuple[int, str]]:
        import io

        from pypdf import PdfReader

        pdf_bytes = self._get_pdf_bytes(doc)
        reader = PdfReader(io.BytesIO(pdf_bytes))
        # An empty password opens a file that only restricts printing or copying.
        if reader.is_encrypted and not reader.decrypt(""):
            raise ValueError("the PDF needs a password; upload a copy without one")

        pieces: list[list[Piece]] = []
        for page in reader.pages:
            drawn: list[Piece] = []

            def keep(text, page_matrix, text_matrix, _font, size, drawn=drawn) -> None:
                scale = page_matrix[3] * text_matrix[3]
                height = text_matrix[4] * page_matrix[1] + text_matrix[5] * page_matrix[3] + page_matrix[5]
                # Text that pypdf put a space before comes with an empty place. The next call has it.
                if drawn and drawn[-1].height is None:
                    drawn[-1].height = height
                nowhere = text.strip() and not any(text_matrix[4:])
                drawn.append(Piece(text, round(abs(size * scale), 1), None if nowhere else height))

            text = page.extract_text(visitor_text=keep) or ""
            for piece in drawn[-1:]:
                piece.height = piece.height or 0.0
            # Without every piece, the page's own text is the better answer.
            whole = "".join(piece.text for piece in drawn) == text
            pieces.append(drawn if whole else [Piece(text, 0.0, 0.0)])
        return list(enumerate(strip_line_numbers(set_notes_apart(pieces)), start=1))

    def _scanned_pages(self, doc: DocumentInput, empty: list[int], short: list[int]) -> tuple[list[int], list[int]]:
        """The *empty* pages that hold an image, and the *short* ones that a scan fills."""
        import io

        from pypdf import PdfReader

        try:
            reader = PdfReader(io.BytesIO(self._get_pdf_bytes(doc)))
            return (
                [page for page in empty if _holds_image(reader.pages[page - 1].get("/Resources"), set())],
                [page for page in short if _is_stamped_scan(reader.pages[page - 1])],
            )
        except Exception:  # noqa: BLE001 - a broken picture must not cost the text
            logger.warning("Could not look for scanned pages", exc_info=True)
            return [], []

    # -- Public interface --------------------------------------------------

    def ingest(self, doc: DocumentInput) -> str:
        text, _ = self.ingest_with_elements(doc)
        return text

    def ingest_with_elements(self, doc: DocumentInput) -> tuple[str, list[TextElement]]:
        text, elements, _ = self.ingest_with_notices(doc)
        return text, elements

    def ingest_with_notices(self, doc: DocumentInput) -> tuple[str, list[TextElement], list[str]]:
        pages = self._extract_pages_pypdf(doc)

        elements: list[TextElement] = []
        empty: list[int] = []
        short: list[int] = []

        read = _strip_page_furniture(pages)
        for page_num, text in read:
            text = self._normalize_pdf_text(text.replace(NOTES_START, ""))
            if text.strip() in ("", str(page_num)):  # A stamped page number is not the page's text.
                empty.append(page_num)
            elif len(text.split()) < _STAMP_WORDS:
                short.append(page_num)
            for para in text.split("\n\n"):
                para = para.strip()
                if para:
                    elements.append(
                        TextElement(
                            text=para,
                            element_type="paragraph",
                            page=page_num,
                        )
                    )

        scanned, stamped = self._scanned_pages(doc, empty, short) if empty or short else ([], [])
        notices = [_scanned_notice(scanned, len(pages))] if scanned else []
        if stamped:
            notices.append(_scanned_notice(stamped, len(pages), "gave only a few words, such as a stamp"))
        return self._normalize_pdf_text(_join_pages(read)), elements, notices

    def _normalize_pdf_text(self, text: str) -> str:
        text = _LINE_END_HYPHEN.sub(_rejoin_hyphen, text)
        # Soft-wrap repair: join lines that don't end with sentence terminators
        text = re.sub(r"(?<![.!?:;\n])\n(?=[a-z])", " ", text)
        return text
