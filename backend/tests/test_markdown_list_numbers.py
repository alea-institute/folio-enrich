"""A Markdown list keeps its numbers, so that they can be cited."""

import pytest

from app.models.document import DocumentFormat, DocumentInput
from app.services.ingestion.registry import ingest


def _read(source: str) -> list[str]:
    text = ingest(DocumentInput(content=source, format=DocumentFormat.MARKDOWN))
    return [line for line in text.splitlines() if line]


@pytest.mark.parametrize(("source", "lines"), [
    ("1. Rent\n2. Term\n", ["1. Rent", "2. Term"]),
    ("3) Rent\n4) Term\n", ["3) Rent", "4) Term"]),
    ("1. Rent\n1. Term\n", ["1. Rent", "2. Term"]),
    ("1. Rent\n   1. monthly\n   2. yearly\n2. Term\n", ["1. Rent", "1. monthly", "2. yearly", "2. Term"]),
    ("1. Rent\n\n   It is due.\n\n2. **Term** of years\n", ["1. Rent", "It is due.", "2. Term of years"]),
    ("1. - Rent\n   - Late fee\n2. Term\n", ["Rent", "Late fee", "2. Term"]),
    ("1.\n2. Term\n\nAfter.\n", ["2. Term", "After."]),
    ("1. Rent\n3.\n\nAfter.\n", ["1. Rent", "After."]),
])
def test_the_numbers_stay(source, lines):
    assert _read(source) == lines


def test_bullets_and_plain_text_get_none():
    assert _read("- Rent\n- Term\n\nSection 1. Use\n") == ["Rent", "Term", "Section 1. Use"]
