"""An HTML list keeps the numbers that a browser shows, so that they can be cited."""

import pytest

from app.models.document import DocumentFormat, DocumentInput
from app.services.ingestion.registry import ingest, ingest_with_elements


def _read(html: str) -> list[str]:
    return ingest(DocumentInput(content=html, format=DocumentFormat.HTML)).splitlines()


def test_a_nested_list():
    assert _read(
        "<ol><li>Rent<ol type=a><li><p>monthly</p></li><li>yearly</li></ol></li><li><b>Term</b> of years</li></ol>"
    ) == ["1. Rent", "a. monthly", "b. yearly", "2. Term of years"]


@pytest.mark.parametrize(("attributes", "numbers"), [
    ("", "1 2"), ("start=5", "5 6"), ("type=A start=26", "Z AA"), ("type=i start=3", "iii iv"), ("type=I", "I II"),
    ("reversed", "2 1"), ("start=x", "1 2"), ('style="list-style-type: lower-roman"', "i ii"),
    ('style="margin:0; list-style: upper-alpha inside"', "A B"),
])
def test_the_lists_own_numbering(attributes, numbers):
    first, second = numbers.split()
    assert _read(f"<ol {attributes}><li>x</li><li>y</li></ol>") == [f"{first}. x", f"{second}. y"]


def test_an_items_own_value():
    assert _read("<ol><li>x</li><li value=7>y</li><li>z</li></ol>") == ["1. x", "7. y", "8. z"]


@pytest.mark.parametrize("html", [
    "<ul><li>x</li></ul>", '<ol style="list-style:none"><li>x</li></ol>', "<nav><ol><li>x</li></ol></nav>",
], ids=["bullets", "switched-off", "menu"])
def test_no_number_where_the_reader_sees_none(html):
    assert _read(html) == ["x"]


def test_a_number_typed_by_hand_is_not_doubled():
    assert _read("<ol><li>1. x</li><li>(2) y</li><li>3 days</li></ol>") == ["1. x", "(2) y", "3. 3 days"]


def test_an_item_with_no_text_of_its_own_still_counts():
    assert _read("<ol><li><ol type=a><li>x</li></ol></li><li>y</li></ol>") == ["a. x", "2. y"]


def test_items_left_open():
    assert _read("<ol><li>x<li>y</ol>") == ["1. x", "2. y"]


def test_the_elements_carry_the_number_too():
    _, elements = ingest_with_elements(DocumentInput(content="<ol><li>x</li></ol>", format=DocumentFormat.HTML))
    assert [item.text for item in elements] == ["1. x"]


def test_an_amount_is_not_a_number_typed_by_hand():
    assert _read("<ol><li>1.5 million dollars<li>2.1 Term</ol>") == ["1. 1.5 million dollars", "2.1 Term"]


@pytest.mark.timeout(5)
def test_a_very_deep_list_reads_quickly():
    depth = 6000
    assert _read("<ol><li>" * depth + "End" + "</li></ol>" * depth) == ["1. End"]
