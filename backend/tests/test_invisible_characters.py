"""A character no reader sees must not hide a word from the matchers."""

import pytest

from app.services.individual.entity_extractors import DurationExtractor
from app.services.matching.aho_corasick import AhoCorasickMatcher
from app.services.normalization.normalizer import normalize_and_chunk, normalize_whitespace


@pytest.mark.parametrize(
    ("raw", "clean"),
    [
        ("the ten\u00adant pays", "the tenant pays"),
        ("breach of con\u00ad\ntract", "breach of contract"),
        ("breach of con\u00ad \r\n  tract", "breach of contract"),
        ("and/\u200bor indemni\u200bfication", "and/or indemnification"),
        ("force\u2060 majeure", "force majeure"),
        ("\ufeffAGREEMENT", "AGREEMENT"),
        ("con\ufb01dential o\ufb03ce \ufb02oor", "confidential office floor"),
        ("Section 2\u00ad\n(a) Rent", "Section 2\n(a) Rent"),
        ("می\u200cخواهم", "می\u200cخواهم"),
        ("👩\u200d⚖️ judge", "👩\u200d⚖️ judge"),
        ("plain text\n\nstays", "plain text\n\nstays"),
    ],
)
def test_invisible_characters_leave_whole_words(raw, clean):
    assert normalize_whitespace(raw) == clean


def test_matchers_find_a_word_that_held_an_invisible_character():
    text = normalize_and_chunk("The ten\u00adant's con\ufb01dential notice runs thir\u200bty days.").full_text
    matcher = AhoCorasickMatcher()
    matcher.add_patterns({"tenant": "t", "confidential": "c"})
    matcher.build()
    assert {text[m.start:m.end] for m in matcher.search(text)} == {"tenant", "confidential"}
    [duration] = DurationExtractor().extract_sync(text)
    assert text[duration.span.start:duration.span.end] == "thirty days"
