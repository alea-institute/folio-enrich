from __future__ import annotations

from app.models.document import DocumentInput
from app.services.ingestion.base import IngestorBase
from app.services.ingestion.line_numbers import strip_line_numbers
from app.services.ingestion.pdf_ingestor import join_text_pages


class PlainTextIngestor(IngestorBase):
    def ingest(self, doc: DocumentInput) -> str:
        pages = doc.content.replace("\r\n", "\n").split("\f")
        stripped = strip_line_numbers(pages)
        if stripped is pages:
            return doc.content
        # A transcript's text file has the pages of the printed one.
        return join_text_pages(stripped) if len(pages) > 1 else stripped[0]
