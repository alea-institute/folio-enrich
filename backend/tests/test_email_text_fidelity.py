"""Memos stay whole, and email parsing keeps every recipient and body."""

from __future__ import annotations

import base64

import olefile
import pytest

from app.models.document import DocumentFormat, DocumentInput
from app.services.ingestion.email_ingestor import EmailIngestor
from app.services.ingestion.registry import detect_format, ingest

from .test_email_ingestion import _FakeOle

MEMO = (
    "TO: Bob\nFROM: Ann\nCC: Carl\nDate: May 1, 2026\nRE: Acme merger\n\n"
    "The board met.\nNote: the parties disagree."
)


def _pasted(text: str) -> str:
    return ingest(DocumentInput(content=text, format=detect_format(None, text)))


@pytest.mark.parametrize(
    "text",
    [
        MEMO,
        "To: Bob\nFrom: Ann\nSubject: Acme\nNote: the parties disagree.",
        "Date: May 1, 2026\nThe parties agree as follows.",
        "To: ann@example.com\nFrom: bob@example.com\nRe: Acme\n\nPlease review.",
    ],
)
def test_pasted_memo_keeps_every_line(text):
    assert detect_format(None, text) == DocumentFormat.PLAIN_TEXT
    assert _pasted(text) == text


@pytest.mark.parametrize(
    "headers",
    [
        "From: ann@example.com\nTo: bob@example.com\nSubject: Acme",
        "Received: from mail\n by host\nFrom: Ann\nSubject: Acme",
        "Message-ID: <1@example.com>\nFrom: Ann\nX-Priority: 1\nSubject: Acme",
        "MIME-Version: 1.0\nFrom: Ann\nSubject: Acme",
    ],
)
def test_pasted_email_is_still_parsed(headers):
    text = f"{headers}\n\nPlease review."

    assert detect_format(None, text) == DocumentFormat.EMAIL
    assert _pasted(text).endswith("Subject: Acme\n\nPlease review.")


def test_eml_keeps_copied_recipients():
    eml = "From: ann@example.com\nTo: bob@example.com\nCc: carl@example.com\nSubject: Acme\n\nHi."

    text = EmailIngestor().ingest(DocumentInput(content=eml, filename="m.eml"))

    assert text == eml


def test_eml_with_unknown_charset_still_reads():
    eml = "From: ann@example.com\nContent-Type: text/plain; charset=x-unknown\n\nCafé lease.\n"
    content = base64.b64encode(eml.encode()).decode()

    text = EmailIngestor().ingest(DocumentInput(content=content, filename="m.eml"))

    assert "Café lease." in text


def test_html_only_msg_keeps_its_body_and_copies(monkeypatch):
    streams = {
        "__substg1.0_0E03001F": "Carl".encode("utf-16-le"),
        "__substg1.0_10130102": "<p>The café <b>lease</b> ends.</p>".encode(),
    }
    monkeypatch.setattr(olefile, "OleFileIO", lambda *_: _FakeOle(streams))

    text = EmailIngestor().ingest(DocumentInput(content="eA==", filename="m.msg"))

    assert text == "Cc: Carl\n\nThe café lease ends."
