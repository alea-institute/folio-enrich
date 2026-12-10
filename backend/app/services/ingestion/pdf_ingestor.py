from __future__ import annotations

import re

from app.models.document import DocumentInput, TextElement
from app.services.ingestion.base import IngestorBase

# PDF text extraction uses pypdf (pure-Python, BSD). PyMuPDF was removed to keep
# folio-enrich cleanly MIT-compatible (PyMuPDF is AGPL-3.0). See THIRD-PARTY.md.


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

        for page_num, text in pages:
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
        # Dehyphenation: rejoin words split across lines
        text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)
        # Soft-wrap repair: join lines that don't end with sentence terminators
        text = re.sub(r"(?<![.!?:;\n])\n(?=[a-z])", " ", text)
        # A number can be the entire content of a page.
        if not text.strip().isdecimal():
            text = re.sub(r"\n\s*\d+\s*\n", "\n", text)
        return text
