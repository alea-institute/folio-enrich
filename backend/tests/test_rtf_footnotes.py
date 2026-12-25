"""An RTF file's footnotes and endnotes follow its body, as a Word file's do."""

import pytest

from app.models.document import DocumentFormat, DocumentInput
from app.services.ingestion.registry import ingest
from app.services.normalization.normalizer import normalize_whitespace


def _read(rtf: str) -> str:
    return normalize_whitespace(ingest(DocumentInput(content=rtf, format=DocumentFormat.RTF)))


@pytest.mark.parametrize("group", [r"{\footnote ", r"{\*\footnote ", r"{\footnote\ftnalt "])
def test_a_note_follows_the_body_and_leaves_its_sentence_whole(group):
    rtf = (
        r"{\rtf1\ansi The tenant{\super\chftn}" + group
        + r"\pard\plain{\super\chftn } See {\i Smith} on negligence.}"
        + r" must pay.\par Second paragraph.\par}"
    )
    assert _read(rtf) == (
        "The tenant must pay.\nSecond paragraph.\n\nSee Smith on negligence."
    )


def test_notes_keep_their_order():
    rtf = r"{\rtf1\ansi A{\footnote First.} b{\footnote Second \{braced\}.} c.}"
    assert _read(rtf) == "A b c.\nFirst.\nSecond {braced}."


def test_a_note_in_a_table_cell_and_an_accent_in_a_note():
    rtf = r"{\rtf1\ansi\trowd\intbl Rent{\footnote Caf\'e9 \u937?.}\cell Due\cell\row}"
    assert _read(rtf) == "Rent\nDue\n\nCafé Ω."


@pytest.mark.parametrize(
    ("rtf", "text"),
    [
        (r"{\rtf1\ansi No notes here.}", "No notes here."),
        (r"{\rtf1\ansi The word \\footnote stays.}", r"The word \footnote stays."),
        (r"{\rtf1\ansi Cut off {\footnote mid note", "Cut off"),
        (r"{\rtf1\ansi {\header{\footnote Hidden.}} Body.}", "Body.\nHidden."),
    ],
)
def test_other_documents(rtf, text):
    assert _read(rtf) == text
