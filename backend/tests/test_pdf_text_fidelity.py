"""PDF cleanup must repair layout without changing what the document says."""

from __future__ import annotations

import pytest

from app.models.document import DocumentInput
from app.services.ingestion.pdf_ingestor import PDFIngestor


def _ingest(monkeypatch, *pages: str) -> str:
    ingestor = PDFIngestor()
    numbered = list(enumerate(pages, start=1))
    monkeypatch.setattr(ingestor, "_extract_pages_pypdf", lambda _: numbered)
    return ingestor.ingest(DocumentInput(content="", filename="test.pdf"))


@pytest.mark.parametrize(
    ("wrapped", "expected"),
    [
        ("pages 100-\n105", "pages 100-105"),
        ("Rule 10b-\n5", "Rule 10b-5"),
        ("Case No. 12-\n345", "Case No. 12-345"),
        ("Ms. Smith-\nJones testified", "Ms. Smith-Jones testified"),
        ("the agree-\nment", "the agreement"),
        ("DEFEN-\nDANT", "DEFENDANT"),
    ],
)
def test_line_end_hyphen(monkeypatch, wrapped, expected):
    assert _ingest(monkeypatch, wrapped) == expected


def test_table_figures_survive(monkeypatch):
    assert _ingest(monkeypatch, "Total\n5000\nDue", "Balance\n750") == "Total\n5000\nDue\n\nBalance\n750"


def test_physical_page_numbers_go(monkeypatch):
    assert _ingest(monkeypatch, "One.\n1", "Two.\n2\n") == "One.\n\nTwo.\n"


def test_offset_page_numbers_go(monkeypatch):
    # A brief whose body starts at page 7 of the filing.
    assert _ingest(monkeypatch, "7\nOne.", "8\nTwo.") == "One.\n\nTwo."


def test_pleading_line_numbers_go(monkeypatch):
    page = "\n".join(f"{n}\nLine {n}." for n in range(1, 29))

    assert _ingest(monkeypatch, page) == "\n".join(f"Line {n}." for n in range(1, 29))
