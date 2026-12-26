"""An address keeps its state and ZIP code when the state is spelled out, on every common kind of street."""

import pytest

from app.services.individual.entity_extractors import AddressExtractor


def _addresses(text: str) -> list[str]:
    return [item.mention_text for item in AddressExtractor().extract_sync(text)]


@pytest.mark.parametrize("address", [
    "1847 West Belmont Avenue, Chicago, Illinois 60657",
    "77 West Wacker Drive, Suite 4500, Chicago, Illinois 60601",
    "12 Main Street, Albany, New York 12207-1234",
    "5 Capitol Street, Charleston, West Virginia",
    "900 Industrial Parkway, Joliet, Illinois 60435",
    "400 Nicollet Mall, Suite 2200, Minneapolis, Minnesota 55401",
    "10 Rockefeller Plaza, New York, NY 10020",
    "8 Union Square, Boston, MA 02108",
])
def test_the_whole_address_is_read(address):
    assert _addresses(f"Notices go to {address}, by mail.") == [address]


def test_an_area_is_no_address():
    assert _addresses("The suite has 500 Rentable Square Feet. It adds 20 Usable Square Meters.") == []


def test_a_word_that_begins_like_a_state_code_is_not_cut():
    assert _addresses("12 Main Street, Boston, MASSACHUSETTS") == ["12 Main Street, Boston"]
