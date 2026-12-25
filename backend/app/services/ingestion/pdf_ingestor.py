from __future__ import annotations

import re

from app.models.document import DocumentInput, TextElement
from app.services.ingestion.base import IngestorBase

# PDF text extraction uses pypdf (pure-Python, BSD). PyMuPDF was removed to keep
# folio-enrich cleanly MIT-compatible (PyMuPDF is AGPL-3.0). See THIRD-PARTY.md.


# The next word stays unconsumed, so it can itself end in a hyphen ("inter-/nation-/al").
_LINE_END_HYPHEN = re.compile(r"(?<!\w)(\w+)-\n(?=(\w+))")
_NUMBER_LINE = re.compile(r"[ \t]*(\d+)[ \t]*")
_PLEADING_LINES = 20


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
    found = ((i, _NUMBER_LINE.fullmatch(lines[i])) for i in (filled[0], filled[-1]))
    return {i: int(match[1]) for i, match in found if match}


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

        pages = []
        for page_num, page in enumerate(reader.pages, start=1):
            pages.append((page_num, page.extract_text() or ""))
        return pages

    # -- Public interface --------------------------------------------------

    def ingest(self, doc: DocumentInput) -> str:
        text, _ = self.ingest_with_elements(doc)
        return text

    def ingest_with_elements(self, doc: DocumentInput) -> tuple[str, list[TextElement]]:
        pages = self._extract_pages_pypdf(doc)

        elements: list[TextElement] = []
        page_texts: list[str] = []

        for page_num, text in _strip_page_furniture(pages):
            text = self._normalize_pdf_text(text)
            page_texts.append(text)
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

        return "\n\n".join(page_texts), elements

    def _normalize_pdf_text(self, text: str) -> str:
        text = _LINE_END_HYPHEN.sub(_rejoin_hyphen, text)
        # Soft-wrap repair: join lines that don't end with sentence terminators
        text = re.sub(r"(?<![.!?:;\n])\n(?=[a-z])", " ", text)
        return text
