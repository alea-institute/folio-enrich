"""A PDF's footnotes stay out of the sentence that runs over the page, and their marks out of the text."""

import base64
import io
import re

import pytest
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from app.models.document import DocumentFormat, DocumentInput
from app.services.ingestion.registry import ingest, ingest_with_elements

START = "The tenant claims that the landlord committed a breach of"
Drawn = tuple[str, float, float, float]  # text, size, x, y


def _pdf(*pages: list[Drawn]) -> DocumentInput:
    writer = PdfWriter()
    name = NameObject
    font = DictionaryObject({
        name("/Type"): name("/Font"), name("/Subtype"): name("/Type1"), name("/BaseFont"): name("/Helvetica")})
    for drawn in pages:
        page = writer.add_blank_page(width=612, height=792)
        page[name("/Resources")] = DictionaryObject({name("/Font"): DictionaryObject({name("/F1"): font})})
        stream = DecodedStreamObject()
        stream.set_data("\n".join(
            f"BT /F1 {size} Tf 1 0 0 1 {x} {y} Tm ({text}) Tj ET" for text, size, x, y in drawn).encode("latin-1"))
        page[name("/Contents")] = writer._add_object(stream)
    out = io.BytesIO()
    writer.write(out)
    return DocumentInput(content=base64.b64encode(out.getvalue()).decode(), format=DocumentFormat.PDF)


def _read(*pages: list[Drawn]) -> str:
    return re.sub(" +", " ", ingest(_pdf(*pages)))  # pypdf doubles some spaces.


def _cited(mark: str = "1", raise_by: float = 5) -> list[Drawn]:
    """"The lease ended.¹" and a sentence that the page cuts."""
    return [("The lease ended in May.", 12, 72, 700), (mark, 7, 206, 700 + raise_by), (START, 12, 72, 680)]


NOTE = [("1", 6, 72, 104), (" See ECF No. 69.", 10, 76, 100)]
NEXT = [("contract. It sues.", 12, 72, 700)]


@pytest.mark.parametrize("note", [
    NOTE, [("1 See ECF No. 69.", 10, 72, 100)], [("1", 12, 72, 100), (" See ECF No. 69.", 12, 80, 100)],
    [("1", 6, 72, 108), ("See ECF No. 69.", 10, 76, 100)], [("1. See ECF No. 69.", 10, 72, 100)],
], ids=["raised", "level", "body-size", "high", "dot"])
def test_a_note_moves_below_the_sentence_it_cut(note):
    label = "1." if "1." in note[0][0] else "1"
    assert _read([*_cited(), *note], NEXT) == (
        f"The lease ended in May.\n{START} contract. It sues.\n{label} See ECF No. 69.")


def test_a_header_a_footer_and_the_next_pages_note():
    def page(number: int, *drawn: Drawn) -> list[Drawn]:
        return [("Case 1:23-cv-04567", 12, 72, 750), *drawn, (f"Page {number} of 2", 12, 280, 40)]

    text = _read(
        page(1, *_cited(), *NOTE), page(2, *NEXT, ("2", 7, 170, 705), ("2", 6, 72, 104), (" Id. at 4.", 10, 76, 100)))
    assert text == (
        f"Case 1:23-cv-04567\nThe lease ended in May.\n{START} contract. It sues.\n1 See ECF No. 69.\n2 Id. at 4.")


def test_a_note_waits_until_the_sentence_ends():
    middle = [("contract, and that the landlord then refused every offer to", 12, 72, 700)]
    text = _read([*_cited(), *NOTE], middle, [("cure it.", 12, 72, 700)])
    assert text.endswith(f"{START} contract, and that the landlord then refused every offer to cure it.\n1 See ECF No. 69.")


def test_a_note_that_goes_on_over_the_page():
    first = [*_cited(), ("1 The parties dispute whether the notice that the", 10, 72, 100)]
    second = [*NEXT, ("tenant sent was timely.", 10, 72, 100), ("Draft", 12, 280, 40)]
    assert _read(first, second) == (
        f"The lease ended in May.\n{START} contract. It sues.\n1 The parties dispute whether the notice that the "
        "tenant sent was timely.\nDraft")


def test_the_notes_stay_where_no_sentence_is_cut():
    assert _read([*_cited()[:2], *NOTE], [("Next.", 12, 72, 700)]) == (
        "The lease ended in May.\n1 See ECF No. 69.\n\nNext.")


@pytest.mark.parametrize(("mark", "raise_by"), [("1", 5), ("1", 10), ("12", 4), ("*", 5), ("1, 2", 5)])
def test_a_mark_after_a_full_stop_goes(mark, raise_by):
    assert _read([*_cited(mark, raise_by)[:2], (" It was renewed.", 12, 216, 700)]).split() == (
        "The lease ended in May. It was renewed.".split())


def test_a_mark_inside_a_sentence_goes_when_its_note_is_there():
    page = [("The lease", 12, 72, 700), ("1", 7, 122, 705), (" ended.", 12, 128, 700)]
    assert _read([*page, *NOTE]) == "The lease ended.\n1 See ECF No. 69."
    assert _read(page) == "The lease1 ended."


def test_an_exponent_and_a_small_level_number_stay():
    assert _read([("10 m", 12, 72, 700), ("2", 7, 96, 705), (" of floor.", 12, 100, 700), ("7", 7, 160, 700)]) == (
        "10 m2 of floor. 7")


def test_a_list_with_the_same_number_is_no_note():
    listed = [("The lease ended.", 12, 72, 700), ("1", 7, 164, 705), ("1. Rent", 12, 72, 600), ("2. Term", 12, 72, 580)]
    assert _read([*listed, (START, 12, 72, 560), *NOTE], NEXT) == (
        f"The lease ended.\n1. Rent\n2. Term\n{START} contract. It sues.\n1 See ECF No. 69.")


def test_the_elements_hold_no_stray_character():
    _, elements = ingest_with_elements(_pdf([*_cited(), *NOTE], NEXT))
    assert [item.text for item in elements] == [
        f"The lease ended in May.\n{START}\n1 See ECF No. 69.", "contract. It sues."]


@pytest.mark.timeout(20)
def test_a_page_with_very_many_marks_reads_quickly():
    page = [("a.", 12, 72, 700), ("1", 7, 80, 705)] * 20_000
    assert "1" not in _read(page)


def test_a_high_mark_before_the_note_keeps_the_notes_place():
    page = [("The lease", 12, 72, 700), ("1", 7, 122, 711), ("ended.", 12, 128, 700), *_cited()[2:], *NOTE]
    assert _read(page, NEXT) == f"The lease ended.\n{START} contract. It sues.\n1 See ECF No. 69."


def test_a_sideways_page_keeps_its_numbers():
    """Text that runs up the page has no size of its own, so a lone number looked small and raised."""
    lines = ["The rent is due on the first day.", "12", "months are payable in advance.", "3", "keys go to the tenant."]
    document = _pdf([("x", 12, 0, 0)])
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(base64.b64decode(document.content))))
    stream = DecodedStreamObject()
    stream.set_data("\n".join(
        f"BT /F1 11 Tf 0 1 -1 0 {100 + 14 * row} 40 Tm ({text}) Tj ET" for row, text in enumerate(lines)).encode())
    writer.pages[0][NameObject("/Contents")] = writer._add_object(stream)
    out = io.BytesIO()
    writer.write(out)
    text = ingest(DocumentInput(content=base64.b64encode(out.getvalue()).decode(), format=DocumentFormat.PDF))
    assert text.split() == " ".join(lines).split()
