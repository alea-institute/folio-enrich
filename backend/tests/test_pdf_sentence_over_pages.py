"""A sentence that runs from one PDF page to the next stays whole."""

import base64
import io

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from app.models.document import DocumentFormat, DocumentInput
from app.services.ingestion.registry import ingest, ingest_with_elements

START = "The tenant claims that the landlord committed a breach of"
ECF = "Case 1:23-cv-04567 Document 45 Filed 03/14/24 Page {} of 3"


def _pdf(*pages: str) -> DocumentInput:
    writer = PdfWriter()
    name = NameObject
    font = DictionaryObject({
        name("/Type"): name("/Font"), name("/Subtype"): name("/Type1"), name("/BaseFont"): name("/Helvetica")})
    for text in pages:
        page = writer.add_blank_page(width=612, height=792)
        page[name("/Resources")] = DictionaryObject({name("/Font"): DictionaryObject({name("/F1"): font})})
        stream = DecodedStreamObject()
        lines = " 0 -14 Td ".join(f"({line}) Tj" for line in text.split("\n"))
        stream.set_data(f"BT /F1 9 Tf 40 760 Td {lines} ET".encode("latin-1"))
        page[name("/Contents")] = writer._add_object(stream)
    out = io.BytesIO()
    writer.write(out)
    return DocumentInput(content=base64.b64encode(out.getvalue()).decode(), format=DocumentFormat.PDF)


def _read(*pages: str) -> str:
    return ingest(_pdf(*pages))


def _between(header: str, footer: str) -> str:
    """Three pages with the same header and footer; the sentence runs from page 2 to page 3."""
    bodies = ["First.", f"Second.\n{START}", "contract. Third."]
    return _read(*("\n".join(filter(None, [header.format(i), body, footer.format(i)])) for i, body in enumerate(bodies, 1)))


@pytest.mark.parametrize(("header", "footer"), [
    ("", ""), ("Execution Version", ""), ("", "DRAFT"), (ECF, "{}"), ("Execution Version\nPrivileged", "Page {} of 3"),
    ("", "- {} -"), (ECF, "Doc ID 99\nPage {}"),
], ids=["none", "header", "footer", "court", "two-lines", "dashes", "two-below"])
def test_the_sentence_stays_whole(header, footer):
    text = _between(header, footer)
    assert f"{START} contract. Third." in text
    assert "Second." in text
    if header:
        assert header.format(1) in text  # The first page keeps its header.


@pytest.mark.parametrize(("last", "first"), [
    (f"{START} the Security", "Deposit Act. Next."), (START.upper(), "CONTRACT. NEXT."),
    (f"{START} contract on May 1,", "2024. Next."),
], ids=["name", "capitals", "year"])
def test_a_capital_or_a_number_can_go_on_too(last, first):
    assert _read(last, first) == f"{last}\n{first}"


def test_a_word_split_by_the_page_break_is_joined():
    assert _read(f"{START} the agree-", "ment. Next.") == f"{START} the agreement. Next."


@pytest.mark.parametrize(("last", "first"), [
    (f"{START} contract.", "The landlord denies it."),
    (f'{START} contract."', "Next."),
    ("IN WITNESS WHEREOF", "Exhibit A"),
    (f"{START} contract", "SECOND CAUSE OF ACTION"),
    (f"{START} contract and", "2.1 Rent is due."),
    (f"{START} contract and", "(a) rent."),
    (f"{START} contract and", "a. rent."),
    ("42", "second"),
], ids=["ended", "quoted", "short", "heading", "section", "item", "letter", "number"])
def test_other_pages_stay_apart(last, first):
    assert _read(last, first) == f"{last}\n\n{first}"


def test_a_header_stays_where_no_sentence_runs_on():
    text = _read("Execution Version\nFirst page.", "Execution Version\nSecond page.")
    assert text == "Execution Version\nFirst page.\n\nExecution Version\nSecond page."


def test_a_line_that_only_looks_like_a_header_stays():
    text = _read("Rent 2023 is $500.\nx", f"Rent 2024 is $900.\n{START}", "Rent 2029 is $100. contract.")
    assert "Rent 2029 is $100. contract." in text


def test_pages_that_are_all_alike_keep_their_text():
    assert _read(*[START] * 3).count(START) == 3


def test_a_blank_page_between_keeps_the_halves_apart():
    assert _read(START, "", "contract.") == f"{START}\n\n\n\ncontract."


def test_each_element_still_belongs_to_its_page():
    _, elements = ingest_with_elements(_pdf(START, "contract."))
    assert [(item.page, item.text) for item in elements] == [(1, START), (2, "contract.")]


def test_a_page_with_only_a_header_and_a_footer():
    header, footer = "Agreement of Acme and Beta", "draft for review"
    pages = [f"{header}\n{words}\n{footer}" for words in ("The tenant shall pay the rent on the first day of", "each month.")]
    text = _read(pages[0], f"{header}\n{footer}", pages[1])
    assert [page.split() for page in text.split("\n\n")] == [
        page.split() for page in (pages[0], f"{header} {footer}", pages[1])]
