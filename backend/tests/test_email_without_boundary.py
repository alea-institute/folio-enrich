"""A multipart email whose boundary is missing or wrong keeps its text."""

import base64

import pytest

from app.models.document import DocumentFormat, DocumentInput
from app.services.ingestion.registry import ingest

HEAD = b"From: a@example.com\nTo: b@example.com\nSubject: Notice\nMIME-Version: 1.0\n"


@pytest.mark.parametrize("encode", [lambda b: base64.b64encode(b).decode(), lambda b: b.decode()],
                         ids=["base64", "raw"])
@pytest.mark.parametrize(
    ("rest", "body"),
    [
        (b"Content-Type: multipart/mixed\n\nThe landlord alleges negligence.\n",
         "The landlord alleges negligence."),
        (b"Content-Type: multipart/mixed; boundary=X\n\nThe landlord alleges negligence.\n",
         "The landlord alleges negligence."),
        ("Content-Type: multipart/alternative\n\nThe tenant’s café lease.\n".encode(),
         "The tenant’s café lease."),
        (b"Content-Type: multipart/mixed\n\n<html><body><p>Rent is due.</p></body></html>",
         "Rent is due."),
    ],
)
def test_text_survives(rest, body, encode):
    text = ingest(DocumentInput(content=encode(HEAD + rest), format=DocumentFormat.EMAIL))
    assert text.split("\n\n", 1)[1].strip() == body
    assert text.encode("utf-8")


def test_an_email_with_only_an_attachment_adds_nothing():
    rest = (
        b"Content-Type: multipart/mixed; boundary=X\n\n--X\nContent-Type: application/pdf\n"
        b"Content-Disposition: attachment; filename=a.pdf\n\nJVBERi0=\n--X--\n"
    )
    text = ingest(DocumentInput(content=(HEAD + rest).decode(), format=DocumentFormat.EMAIL))
    assert "JVBER" not in text
