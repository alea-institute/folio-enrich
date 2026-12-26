"""A court or copyright mention ends where its proper name ends.

The patterns ignored case and allowed any run of words, so a mention took in the
rest of the sentence, and with it the people and amounts named there."""

import pytest

from app.services.individual.deduplicator import deduplicate
from app.services.individual.entity_extractors import (
    CopyrightExtractor,
    CourtExtractor,
    MonetaryAmountExtractor,
)

COURT = CourtExtractor()
COPYRIGHT = CopyrightExtractor()


@pytest.mark.parametrize(
    ("extractor", "text", "expected"),
    [
        (COURT, "The Superior Court of California held that he was liable.", ["Superior Court of California"]),
        (COURT, "The Supreme Court of Delaware affirmed the judgment.", ["Supreme Court of Delaware"]),
        (COURT, "The Supreme Court of the United States granted review.", ["Supreme Court of the United States"]),
        (COURT, "the District Court for the Southern District of New York on May 3", ["District Court for the Southern District of New York"]),
        (COURT, "Circuit Court of St. Louis County ruled", ["Circuit Court of St. Louis County"]),
        (COURT, "the Court of Appeals for the\nNinth Circuit reversed", ["Court of Appeals for the\nNinth Circuit"]),
        (COURT, "SUPERIOR COURT OF THE STATE OF CALIFORNIA\nJOHN SMITH, Plaintiff", ["SUPERIOR COURT OF THE STATE OF CALIFORNIA"]),
        (COURT, "UNITED STATES COURT OF APPEALS\nFOR THE FIFTH CIRCUIT\nNo. 22-1", ["COURT OF APPEALS\nFOR THE FIFTH CIRCUIT"]),
        (COURT, "sued in the Superior Court of California in March 2020", ["Superior Court of California"]),
        (COURT, "the Supreme Court of Delaware and Acme disagree", ["Supreme Court of Delaware"]),
        (COURT, "the district court for good reason agreed", ["district court"]),
        (COURT, "the superior court of the county denied relief", ["superior court"]),
        (COURT, "Doe v. Roe (S.D.N.Y. 1999)", ["S.D.N.Y."]),
        (COURT, "Doe v. Roe (N.D. Cal. 2001) and (M.D. Fla. 2002)", ["N.D. Cal.", "M.D. Fla."]),
        (COURT, "Doe v. Roe (E.D. N.C. 2003) and (S.D. Ohio 2004)", ["E.D. N.C.", "S.D. Ohio"]),
        (COURT, "Dr. Smith, M.D. Anderson Hospital, and E.D. Jones", []),
        (COURT, "the Supreme Court of the state of New York held", ["Supreme Court of the state of New York"]),
        (COURT, "the superior court of the county of Los Angeles held", ["superior court of the county of Los Angeles"]),
        (COURT, "John Smith, M.D. La Jolla, California", []),
        (COURT, "Doe v. Roe (W.D. La. 2005)", ["W.D. La."]),
        (COPYRIGHT, "© 2021 Smith, Jones & Co. LLP. All rights reserved.", ["© 2021 Smith, Jones & Co. LLP"]),
        (COPYRIGHT, "© 2024 Acme, Minneapolis, Minnesota", ["© 2024 Acme"]),
        (COPYRIGHT, "© 2024 eBay Inc. All rights reserved.", ["© 2024 eBay Inc."]),
        (COPYRIGHT, "Copyright 2019 the Regents of the University", ["Copyright 2019 the Regents of the University"]),
        (COPYRIGHT, "© 2024 Acme Holdings. All rights reserved. The tenant pays.", ["© 2024 Acme Holdings"]),
        (COPYRIGHT, "© 2024 Acme Corp. All rights reserved.", ["© 2024 Acme Corp."]),
        (COPYRIGHT, "Copyright 2024 by Acme Holdings, Inc. and the licensee pays", ["Copyright 2024 by Acme Holdings, Inc."]),
        (COPYRIGHT, "Copyright (c) 2020-2024 Johnson & Johnson", ["Copyright (c) 2020-2024 Johnson & Johnson"]),
        (COPYRIGHT, "© 2023 Trustees of Princeton University", ["© 2023 Trustees of Princeton University"]),
        (COPYRIGHT, "© 2024 J. K. Rowling. Used with permission.", ["© 2024 J. K. Rowling"]),
        (COPYRIGHT, "© 2024 Acme Widgets\nAll Rights Reserved", ["© 2024 Acme Widgets"]),
        (COPYRIGHT, "© 2024 all rights reserved", ["© 2024"]),
        (COPYRIGHT, "© 2024 Acme Widget\nCorporation. The tenant pays.", ["© 2024 Acme Widget\nCorporation"]),
        (COPYRIGHT, "© 2024 Acme Holdings,\n  Inc. All rights reserved", ["© 2024 Acme Holdings,\n  Inc."]),
        (COPYRIGHT, "© 2019-2020 Smith &\nJones LLP", ["© 2019-2020 Smith &\nJones LLP"]),
        (COPYRIGHT, "© 2020 The Regents of the\nUniversity of California. All rights", ["© 2020 The Regents of the\nUniversity of California"]),
        (COPYRIGHT, "© 2020 The Regents\nof the University", ["© 2020 The Regents\nof the University"]),
        (COPYRIGHT, "© 2024 Acme\nWidget Works. All rights reserved.", ["© 2024 Acme\nWidget Works"]),
        (COPYRIGHT, "© 2024 Acme\nIntroduction to Law", ["© 2024 Acme"]),
        (COPYRIGHT, "© 2024 Jane Doe\nAcme Corp. agrees to pay", ["© 2024 Jane Doe"]),
        (COPYRIGHT, "© 2024 Acme\nCompany Policies", ["© 2024 Acme"]),
        (COPYRIGHT, "© 2024 Acme Corp.\nAll rights reserved.", ["© 2024 Acme Corp."]),
        (COPYRIGHT, "© 2024 Smith &\n\nJones", ["© 2024 Smith"]),
        (COPYRIGHT, "© 2024 Acme and\nthe licensee pays", ["© 2024 Acme"]),
    ],
)
def test_mention_is_the_whole_name_and_no_more(extractor, text, expected):
    found = extractor.extract_sync(text)
    assert [item.mention_text for item in found] == expected
    assert [text[i.span.start:i.span.end] for i in found] == expected


def test_an_amount_after_a_court_name_survives_deduplication():
    text = "The Superior Court of California awarded damages of $5,000 to Smith."
    found = deduplicate(
        COURT.extract_sync(text) + MonetaryAmountExtractor().extract_sync(text)
    )
    assert sorted(i.mention_text for i in found) == ["$5,000", "Superior Court of California"]
    text = "© 2024 Acme and the licensee paid 5 dollars for it"
    found = deduplicate(
        COPYRIGHT.extract_sync(text) + MonetaryAmountExtractor().extract_sync(text)
    )
    assert sorted(i.mention_text for i in found) == ["5 dollars", "© 2024 Acme"]
