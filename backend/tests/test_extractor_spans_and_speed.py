"""Regex extractors must cover exactly their mention, at linear cost."""

from __future__ import annotations

import random
import re
import time

import pytest

from app.services.individual.entity_extractors import (
    CopyrightExtractor,
    CourtExtractor,
    TrademarkExtractor,
)


@pytest.mark.parametrize(
    ("extractor", "text"),
    [
        (CourtExtractor(), "He sued in Superior Court of Hennepin County \n\n(2019)."),
        (CopyrightExtractor(), "© 2024 Acme Holdings \n\n(all rights reserved)"),
    ],
)
def test_span_covers_exactly_the_mention(extractor, text):
    [found] = extractor.extract_sync(text)

    assert text[found.span.start:found.span.end] == found.mention_text


def test_trademark_cost_is_linear():
    text = "the parties agree to the terms " * 1300  # 40 KB, no punctuation, no mark

    began = time.process_time()  # CPU time, which other programs do not stretch
    found = TrademarkExtractor().extract_sync(text + "Acme®")

    assert len(found) == 1
    assert time.process_time() - began < 1.0
    assert TrademarkExtractor().extract_sync(text) == []


def test_trademark_matches_equal_the_original_pattern_in_each_paragraph():
    # Applied to one paragraph at a time: a blank line ends a mention.
    original = re.compile(r"[\w]+(?:\s+[\w]+)*\s*[®™]")
    rng = random.Random(7)

    for _ in range(3000):
        text = "".join(rng.choices("ab \n.,®™", k=rng.randint(0, 25)))
        found = TrademarkExtractor().extract_sync(text)
        expected, offset = [], 0
        for part in re.split(r"(\n\s*\n)", text):
            expected += [
                (offset + m.start(), offset + m.end(), m.group())
                for m in original.finditer(part)
            ]
            offset += len(part)
        assert [(i.span.start, i.span.end, i.mention_text) for i in found] == expected
