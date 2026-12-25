"""A Markdown table reads as its cells, one per line, without pipes or rules."""

from app.models.document import DocumentFormat, DocumentInput
from app.services.ingestion.registry import ingest


def _read(text: str) -> str:
    return ingest(DocumentInput(content=text, format=DocumentFormat.MARKDOWN))


def test_cells_are_lines():
    text = _read(
        "Duties:\n\n| Party | Duty |\n|-------|:----:|\n"
        "| Tenant | Pay *rent* |\n| Landlord | Keep \\| repair |\n\nEnd."
    )
    assert [line for line in text.split("\n") if line] == [
        "Duties:", "Party", "Duty", "Tenant", "Pay rent", "Landlord", "Keep | repair", "End.",
    ]
    assert "---" not in text


def test_a_row_longer_than_the_header_keeps_its_words():
    text = _read("| Party | Duty |\n|---|---|\n| Tenant | Pay | by *May* 1 |\nEither A | B | C applies.\n")
    assert [line for line in text.split("\n") if line] == [
        "Party", "Duty", "Tenant", "Pay", "by May 1", "Either A", "B", "C applies.",
    ]
    quoted = _read("> | A | B |\n> |---|---|\n> | one | two | three |\n> | four |")
    assert quoted.split() == ["A", "B", "one", "two", "three", "four"]


def test_a_pipe_outside_a_table_stays():
    assert _read("Either A | B applies.\n\n- one | two") == "Either A | B applies.\n\none | two"
