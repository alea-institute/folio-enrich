"""An address ends at a street word, not inside another word, and starts at a whole number."""

import pytest

from app.services.individual.entity_extractors import AddressExtractor


def _found(text: str) -> list[str]:
    return [item.mention_text for item in AddressExtractor().extract_sync(text)]


@pytest.mark.parametrize("text", [
    "2.1 Initial Term. The term of this Lease is ten years.",
    "4 Other Terms and Conditions apply.",
    "12 Monthly Statements follow.",
    "The 3 Remaining Places stay open.",
    "$1,200 Security Drive fee",
    "Section 10.12 Right Way",
])
def test_headings_and_amounts_are_no_address(text):
    assert _found(text) == []


@pytest.mark.parametrize("address", [
    "1200 Harbor Boulevard, Suite 100", "233 South Wacker Drive", "15 Elm Ter.", "88 Oak Terrace", "42 Main St.",
])
def test_addresses_still_count(address):
    assert _found(f"Send it to {address}") == [address]


@pytest.mark.parametrize("before", ["Tenant,", "No.", "(", "Address:"])
def test_an_address_right_after_a_mark_counts(before):
    assert _found(f"{before}100 Main Street") == ["100 Main Street"]
