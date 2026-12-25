"""A defined term may hold hyphens, apostrophes, and other name punctuation."""

import pytest

from app.services.individual.entity_extractors import DefinitionExtractor


@pytest.mark.parametrize(
    ("text", "term"),
    [
        ("“Non-Disclosure Agreement” means this agreement.", "Non-Disclosure Agreement"),
        ("“Seller’s Knowledge” means actual knowledge.", "Seller’s Knowledge"),
        ('"Buyer\'s Counsel" shall mean Acme LLP.', "Buyer's Counsel"),
        ("“Research & Development” means the work.", "Research & Development"),
        ("“Acme, Inc.” refers to the parent.", "Acme, Inc."),
        ("“Common Stock (Class A)” means the shares.", "Common Stock (Class A)"),
        ("“Losses” shall have the meaning in Section 2.", "Losses"),
        ("“Term,” means one year.", "Term"),
        ("“Q” means a quarter.", "Q"),
        ('"Closing Date" means May 1.', "Closing Date"),
    ],
)
def test_term_is_found_whole(text, term):
    [found] = DefinitionExtractor().extract_sync(text)
    assert found.name == term
    assert text[found.span.start:found.span.end] == found.mention_text


@pytest.mark.parametrize(
    "text",
    ["“Losses” meandered.", "He said “Stop,” then left. She means it.", "“- -” means nothing."],
)
def test_other_quotations_are_not_definitions(text):
    assert DefinitionExtractor().extract_sync(text) == []
