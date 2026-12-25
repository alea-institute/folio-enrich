"""An RTF file keeps its section and list numbers, so that they can be cited."""

import pytest

from app.models.document import DocumentFormat, DocumentInput
from app.services.ingestion.registry import ingest

WORD = r"{\listtext\pard\plain\ltrpar \rtlch\fcs1 \af0 \ltrch\fcs0 \fs22 \hich\af31506\dbch\af31505\loch\f31506 %s\tab}"
OFFICE = r"{\listtext\pard\plain  %s\tab}"
OLD = r"{\pntext\pard\plain\f0 %s\tab}{\*\pn\pnlvlbody\pndec{\pntxta .}}"


def _read(body: str) -> str:
    return ingest(DocumentInput(content=r"{\rtf1\ansi\deff0 " + body + "}", format=DocumentFormat.RTF))


@pytest.mark.parametrize("writer", [WORD, OFFICE, OLD], ids=["word", "libreoffice", "old-word"])
def test_the_numbers_stay(writer):
    body = "".join(rf"\pard {writer % number}{text}\par " for number, text in [
        ("1.", "Rent"), ("1.1", "Base Rent"), ("(a)", "monthly"), ("ARTICLE II", "Term"), ("\\'a7 3", "Scope"), (r"\u167?4", "Use")])
    assert _read(body).splitlines() == ["1. Rent", "1.1 Base Rent", "(a) monthly", "ARTICLE II Term", "§ 3 Scope", "§4 Use"]


@pytest.mark.parametrize("bullet", [r"\'b7", r"\bullet", r"\u8226\'95", r"\u61623?", "-", "\u2022"])
def test_a_bullet_stays_out(bullet):
    assert _read(rf"\pard {WORD % bullet}Point\par ").strip() == "Point"


def test_a_deleted_item_leaves_no_number():
    body = rf"\pard {WORD % '1.'}Rent\par \pard {WORD % '2.'}{{\deleted Term}}\par \pard {WORD % '2.'}Use\par "
    assert [line for line in _read(body).splitlines() if line] == ["1. Rent", "2. Use"]


def test_a_number_in_a_table_cell_and_a_note():
    body = rf"\trowd\pard\intbl {WORD % '1.'}Rent\cell {WORD % '2.'}Term\cell\row \pard See{{\footnote \pard {WORD % 'a.'}Note.}} it.\par "
    text = _read(body)
    assert "1. Rent" in text and "2. Term" in text and "a. Note." in text and "See it." in text


def test_plain_text_is_unchanged():
    assert _read(r"\pard Rent is due.\par\pard Now.\par").split() == ["Rent", "is", "due.", "Now."]


@pytest.mark.parametrize("letter", ["o", "q", "v"])
def test_a_bullet_drawn_from_a_letter_stays_out(letter):
    assert _read(rf"{{\listtext\pard\plain\f2 {letter}\tab}}Rent is due.\par").strip() == "Rent is due."
