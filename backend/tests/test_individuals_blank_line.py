"""A blank line ends a paragraph, heading, or signature block, so no individual
may join words from both sides of one."""

import re

import pytest

from app.services.individual.entity_extractors import (
    ALL_EXTRACTORS,
    AddressExtractor,
    CopyrightExtractor,
    CourtExtractor,
    DateExtractor,
    DefinitionExtractor,
    DurationExtractor,
    MonetaryAmountExtractor,
    TrademarkExtractor,
)

_BLANK_LINE = re.compile(r"\n\s*\n")


def _mentions(extractor, text):
    found = extractor.extract_sync(text)
    for item in found:
        assert text[item.span.start:item.span.end] == item.mention_text
    return [item.mention_text for item in found]


@pytest.mark.parametrize(
    ("extractor", "text", "expected"),
    [
        (CourtExtractor(), "Superior Court of Hennepin County\n\nJOHN DOE", ["Superior Court of Hennepin County"]),
        (CopyrightExtractor(), "© 2024 Acme Holdings\n\nThis Agreement", ["© 2024 Acme Holdings"]),
        (AddressExtractor(), "Exhibit 5\n\nMain Street Court\n\nOrder", []),
        (AddressExtractor(), "12 Main Street\n\nMinneapolis Office", ["12 Main Street"]),
        (TrademarkExtractor(), "Schedule of Marks\n\nAcme®", ["Acme®"]),
        (TrademarkExtractor(), "Schedule of Marks\n\n®", []),
        (MonetaryAmountExtractor(), "See Schedule 7\n\nDollars and Cents", []),
        (DurationExtractor(), "Total: 90\n\nDays Outstanding", []),
        (DateExtractor(), "Approved in May\n\n12 2024 units", []),
        (DefinitionExtractor(), '"Notice\n\nTerms" means the following', []),
    ],
)
def test_mention_stops_at_a_blank_line(extractor, text, expected):
    assert _mentions(extractor, text) == expected


def test_every_paragraph_is_searched_at_its_own_offsets():
    text = "Pay $5.\n\nPay $6 by May 1, 2024.\n \nPay $7 for Acme® goods.\n\n"
    assert _mentions(MonetaryAmountExtractor(), text) == ["$5", "$6", "$7"]
    assert _mentions(DateExtractor(), text) == ["May 1, 2024"]
    assert _mentions(TrademarkExtractor(), text) == ["7 for Acme®"]


def test_a_mention_still_crosses_one_line_break():
    assert _mentions(DurationExtractor(), "within thirty\ndays") == ["thirty\ndays"]


def test_no_regex_extractor_crosses_a_blank_line_in_any_layout():
    words = (
        "Superior Court of Ramsey County", "© 2024 Acme", "Holdings", "$5", "million",
        "thirty", "days", "May 1,", "2024", "12 Main", "Street", '"Term"', "means",
        "five", "percent", "subject", "to", "at", "least", "Acme", "®",
    )
    text = "\n\n".join(words) + "\n\n" + "\n \n".join(reversed(words))
    for extractor in ALL_EXTRACTORS:
        if extractor.source == "regex":
            assert not [m for m in _mentions(extractor, text) if _BLANK_LINE.search(m)]
