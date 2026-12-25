"""Windows punctuation in text labeled Latin-1 reads as punctuation."""

import base64

import pytest

from app.models.document import DocumentFormat, DocumentInput
from app.services.ingestion.registry import ingest
from app.services.normalization.normalizer import normalize_whitespace


@pytest.mark.parametrize(
    ("raw", "clean"),
    [
        ("the landlord\x92s duty", "the landlord’s duty"),
        ("\x93Term\x94 means one year \x96 no more", "“Term” means one year – no more"),
        ("a fee of \x805,000", "a fee of €5,000"),
        ("an unused\x81code", "an unused code"),
        ("next\x85line", "next line"),
        ("Café £5 § 2", "Café £5 § 2"),
    ],
)
def test_control_codes_become_punctuation(raw, clean):
    assert normalize_whitespace(raw) == clean


def test_an_email_labeled_latin_1():
    raw = (
        b"From: a@example.com\nTo: b@example.com\nSubject: Rent\n"
        b"Content-Type: text/plain; charset=iso-8859-1\n\nThe landlord\x92s negligence.\n"
    )
    text = ingest(DocumentInput(content=base64.b64encode(raw).decode(), format=DocumentFormat.EMAIL))
    assert "The landlord’s negligence." in normalize_whitespace(text)
