from __future__ import annotations

import logging
import re

from app.models.document import DocumentInput, TextElement
from app.services.ingestion.base import IngestorBase

logger = logging.getLogger(__name__)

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


def _scanned_notice(pages: list[int], total: int) -> str:
    one = len(pages) == 1
    return (
        f"{'Page' if one else 'Pages'} {_page_list(pages)} of {total} gave no text. "
        f"{'It holds an image' if one else 'They hold images'} and may need text recognition (OCR)."
    )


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

    def _pages_with_image(self, doc: DocumentInput, pages: list[int]) -> list[int]:
        """Keep the pages that hold an image. A blank page holds none."""
        import io

        from pypdf import PdfReader

        try:
            reader = PdfReader(io.BytesIO(self._get_pdf_bytes(doc)))
            return [page for page in pages if _holds_image(reader.pages[page - 1].get("/Resources"), set())]
        except Exception:  # noqa: BLE001 - a broken picture must not cost the text
            logger.warning("Could not look for scanned pages", exc_info=True)
            return []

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
        page_texts: list[str] = []
        empty: list[int] = []

        for page_num, text in _strip_page_furniture(pages):
            text = self._normalize_pdf_text(text)
            page_texts.append(text)
            if text.strip() in ("", str(page_num)):  # A stamped page number is not the page's text.
                empty.append(page_num)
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

        scanned = self._pages_with_image(doc, empty) if empty else []
        notices = [_scanned_notice(scanned, len(pages))] if scanned else []
        return "\n\n".join(page_texts), elements, notices

    def _normalize_pdf_text(self, text: str) -> str:
        text = _LINE_END_HYPHEN.sub(_rejoin_hyphen, text)
        # Soft-wrap repair: join lines that don't end with sentence terminators
        text = re.sub(r"(?<![.!?:;\n])\n(?=[a-z])", " ", text)
        return text
