"""A Markdown footnote keeps its text and loses its mark."""

import pytest

from app.models.document import DocumentFormat, DocumentInput
from app.services.ingestion.registry import ingest


def _read(content: str) -> str:
    return ingest(DocumentInput(content=content, format=DocumentFormat.MARKDOWN)).strip()


@pytest.mark.parametrize(
    ("markdown", "text"),
    [
        ("The tenant breached.[^1] Rent is due.\n\n[^1]: See *Smith v. Jones*, 12 F.3d 3.",
         "The tenant breached. Rent is due.\n\nSee Smith v. Jones, 12 F.3d 3."),
        ("Breach.[^1]\n\n[^1]: Ibid.", "Breach.\n\nIbid."),
        ("One.[^a] Two.[^long-name]\n\n[^a]: Id.\n[^long-name]: Id. at 4.", "One. Two.\n\nId.\nId. at 4."),
        ("[^1]: Id.\n\nLater text.[^1]", "Id.\n\nLater text."),
        ("**Bold[^1]** claim.\n\n[^1]: A note[^2] in a note.\n\n[^2]: Yes.",
         "Bold claim.\n\nA note in a note.\n\nYes."),
        ("| Rent[^1] | Due |\n|---|---|\n| 5 | now |\n\n[^1]: Monthly.", "Rent\nDue\n\n5\nnow\n\nMonthly."),
    ],
    ids=["note", "one-word", "names", "note-first", "nested", "table"],
)
def test_a_note_keeps_its_text_only(markdown, text):
    assert _read(markdown) == text


@pytest.mark.parametrize(
    "text",
    ["A mark with no note.[^9]", "Brackets [1] and [sic] stay.", "In line, [^1]: is not a note."],
)
def test_other_brackets_stay(text):
    assert _read(text) == text


def test_links_still_resolve():
    assert _read("See [the lease][1].\n\n[1]: https://example.com/lease") == "See the lease."


def test_code_stays_as_written():
    assert _read("Text.[^1] `[^1]`\n\n```\n[^1]\n```\n\n[^1]: Note.") == "Text. [^1]\n\n[^1]\n\nNote."
