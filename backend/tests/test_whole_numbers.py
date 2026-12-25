"""An amount, duration, percentage, or date covers its whole number or nothing.

The patterns used to match a number's tail ("000 days" in "1,000 days") and the
start of an unrelated word ("one second" in "one secondary purpose")."""

import pytest

from app.services.individual.entity_extractors import (
    ConstraintExtractor,
    DateExtractor,
    DurationExtractor,
    MonetaryAmountExtractor,
    PercentageExtractor,
)

MONEY = MonetaryAmountExtractor()
DATE = DateExtractor()
DURATION = DurationExtractor()
PERCENT = PercentageExtractor()
CONSTRAINT = ConstraintExtractor()


@pytest.mark.parametrize(
    ("extractor", "text", "expected"),
    [
        (MONEY, "paid 10 million dollars", ["10 million dollars"]),
        (MONEY, "paid 5,000 dollars", ["5,000 dollars"]),
        (MONEY, "two hundred and fifty dollars", ["two hundred and fifty dollars"]),
        (MONEY, "One Thousand, Five Hundred Dollars", ["One Thousand, Five Hundred Dollars"]),
        (MONEY, "One Million and 00/100 Dollars", ["One Million and 00/100 Dollars"]),
        (MONEY, "a fee of €1.234,56 is due", ["€1.234,56"]),
        (MONEY, "a fee of 1.234,56 EUR is due", ["1.234,56 EUR"]),
        (MONEY, "often dollars change hands", []),
        (DURATION, "for 1,000 days", ["1,000 days"]),
        (DURATION, "for twenty-five years", ["twenty-five years"]),
        (DURATION, "for one hundred eighty (180) days", ["one hundred eighty (180) days"]),
        (DURATION, "for forty years", ["forty years"]),
        (DURATION, "within ten (10) business days", ["ten (10) business days"]),
        (DURATION, "within 30 calendar days", ["30 calendar days"]),
        (DURATION, "often years pass", []),
        (DURATION, "one secondary purpose", []),
        (DURATION, "two weekends", []),
        (DURATION, "one monthly payment", []),
        (PERCENT, "a 1,000% return", ["1,000%"]),
        (PERCENT, "at 5 percent", ["5 percent"]),
        (PERCENT, "at 0.5 per cent", ["0.5 per cent"]),
        (PERCENT, "at twenty-five percent", ["twenty-five percent"]),
        (PERCENT, "at eleven percent", ["eleven percent"]),
        (PERCENT, "at five (5) percent", ["five (5) percent"]),
        (PERCENT, "zu 10,5 % verzinst", ["10,5 %"]),
        (PERCENT, "at 25 basis points", ["25 basis points"]),
        (DATE, "On Sept. 5, 2023, she", ["Sept. 5, 2023"]),
        (DATE, "docket 12345/67/8901", []),
        (DATE, "docket 1/2/34567", []),
        (DATE, "form 2023-01-155", []),
        (DATE, "on 3/15/2021 and 2023-01-15", ["3/15/2021", "2023-01-15"]),
        (CONSTRAINT, "up to 10 units", ["up to"]),
        (CONSTRAINT, "up to and including 5 units", ["up to and including"]),
        (CONSTRAINT, "up to $5,000", ["up to"]),
        (CONSTRAINT, "up to thirty days", ["up to"]),
        (CONSTRAINT, "bring it up to code, up to a point", []),
    ],
)
def test_number_is_whole_or_absent(extractor, text, expected):
    found = extractor.extract_sync(text)
    assert [item.mention_text for item in found] == expected
    assert [text[i.span.start:i.span.end] for i in found] == expected


@pytest.mark.parametrize(
    "text",
    ["$10 more", "$5M", "$1.5 million", "$2,000", "3-5 days", "15 January 2023",
     "the 5th day of May, 2023", "30 days", "six (6) months", "7%", "ten percent"],
)
def test_ordinary_numbers_read_as_before(text):
    expected = {"$10 more": "$10", "3-5 days": "5 days"}.get(text, text)
    found = [
        item.mention_text
        for extractor in (MONEY, DATE, DURATION, PERCENT)
        for item in extractor.extract_sync(text)
    ]
    assert found == [expected]
