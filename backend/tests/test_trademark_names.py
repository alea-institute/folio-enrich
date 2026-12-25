"""A trademark keeps the punctuation inside its own name."""

import pytest

from app.services.individual.entity_extractors import TrademarkExtractor


@pytest.mark.parametrize(
    "text, mention",
    [
        ("(Coca-Cola®)", "Coca-Cola®"),
        ("(AT&T®)", "AT&T®"),
        ("(Johnson & Johnson®)", "Johnson & Johnson®"),
        ("(McDonald's®)", "McDonald's®"),
        ("(McDonald’s®)", "McDonald’s®"),
        ("(7-Eleven™)", "7-Eleven™"),
        ("(Häagen-Dazs®)", "Häagen-Dazs®"),
        ("(L'Oréal Paris ®)", "L'Oréal Paris ®"),
        ("(Yahoo!®)", "Yahoo!®"),
        ("(Disney+™)", "Disney+™"),
        ("(Nestle\u0301®)", "Nestle\u0301®"),  # decomposed accent
        ("(Acme Care℠)", "Acme Care℠"),  # service mark
    ],
)
def test_mark_keeps_its_whole_name(text, mention) -> None:
    [found] = TrademarkExtractor().extract_sync(text)
    assert found.mention_text == mention
    assert text[found.span.start : found.span.end] == mention


@pytest.mark.parametrize(
    "text, mention",
    [
        ("'Acme®'", "Acme®"),
        ("- Acme®", "Acme®"),
        ("Stop! Acme®", "Acme®"),
        ("widgets - Acme®", "Acme®"),
        ("Apple®-Google™", "Google™"),
    ],
)
def test_punctuation_around_a_name_stays_out(text, mention) -> None:
    assert TrademarkExtractor().extract_sync(text)[-1].mention_text == mention


def test_mark_without_a_name_is_ignored() -> None:
    assert TrademarkExtractor().extract_sync("® !® & ™") == []
