"""The margin numbers of a transcript stay out of its sentences, in a PDF and in a text file."""

import pytest

from app.models.document import DocumentFormat, DocumentInput
from app.services.ingestion.registry import ingest
from tests.test_pdf_footnotes import _pdf

ANSWER = [
    "     Q.   What did you find on the bridge?", "     A.   I found cracks, which I described as a",
    "breach of the maintenance contract, and I told", "the county to close it.",
]
PAGE = ANSWER * 6 + ["     A.   The county then committed a breach of"]
LAST = ["contract, because it kept the bridge open.", *ANSWER]


def _numbered(lines: list[str]) -> list[str]:
    return [f"{number:2}  {line}" for number, line in enumerate(lines, start=1)]


def _text(*pages: list[str]) -> str:
    return ingest(DocumentInput(content="\f".join("\n".join(page) for page in pages), format=DocumentFormat.PLAIN_TEXT))


def _plain(lines: list[str]) -> str:
    return " ".join(" ".join(lines).split())


def _as_pdf(*pages: list[str]) -> str:
    return ingest(_pdf(*[[(line, 10, 72, 740 - 25 * i) for i, line in enumerate(page)] for page in pages]))


@pytest.mark.parametrize("read", [_text, _as_pdf])
def test_the_sentences_are_whole_also_over_the_page(read):
    pages = [["Page 41", *_numbered(PAGE), "Acme Reporting"], ["Page 42", *_numbered(LAST), "Acme Reporting"]]
    text = _plain(read(*pages).split("\n"))
    assert _plain(PAGE + LAST) in text
    assert text.count("Acme Reporting") == 1


def test_pages_that_only_the_count_divides():
    text = _text([*_numbered(PAGE), "", *_numbered(LAST)])
    assert _plain(text.split("\n")) == _plain(PAGE + LAST)


def test_the_column_of_pleading_paper_goes():
    column = [str(number) for number in range(1, 29)]
    first, second = [*column, "The tenant claims a breach of"], [*column, "contract, and it asks for damages."]
    assert _text(first, second) == "The tenant claims a breach of\ncontract, and it asks for damages."
    assert _text(first, ["The end."]).startswith("1\n2\n")


def test_double_spacing_and_an_empty_numbered_line():
    lines = [*_numbered(PAGE), "26"]
    assert _plain(_text(["\n".join([line, ""]) for line in lines]).split("\n")) == _plain(PAGE)


@pytest.mark.parametrize("lines", [
    _numbered(["Pemberton Foods Corporation supply agreement"] * 25), _numbered(["apple", "pear"] * 12), _numbered(PAGE)[:10],
    [f"{number}. the tenant shall pay every month without demand" for number in range(1, 26)],
    [f"{number} the tenant shall pay every month without demand" for number in range(1, 80)],
], ids=["table", "words", "short", "list", "long"])
def test_other_numbers_stay(lines):
    assert _text(lines) == "\n".join(lines)
    assert "25" in _as_pdf(lines) or len(lines) < 25


def test_a_list_in_an_exhibit_keeps_its_numbers():
    exhibit = ["EXHIBIT 14", "Items seized", "on May 1", "at the site", "in Ames:", "1 lamp", "2 chairs", "3 desks"]
    assert _text(_numbered(PAGE), exhibit).endswith("1 lamp\n2 chairs\n3 desks")


def test_windows_line_ends_stay_in_other_text():
    source = "One.\r\nTwo.\fThree."
    assert ingest(DocumentInput(content=source, format=DocumentFormat.PLAIN_TEXT)) == source


@pytest.mark.parametrize("read", [_text, _as_pdf])
def test_the_rows_of_a_long_table_keep_their_numbers(read):
    rows = [f"{number} brass handles for the front door {number * 7}" for number in range(1, 28)]
    assert _plain(read(rows).split("\n")) == _plain(rows)
