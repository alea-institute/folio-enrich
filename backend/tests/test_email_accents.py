"""An email keeps its accents and curly quotes, whichever way it is uploaded."""

import base64
import quopri

import pytest

from app.models.document import DocumentFormat, DocumentInput
from app.services.ingestion.registry import ingest

BODY = "The tenant’s café lease costs £5."


def _email(charset: str | None, encoding: str | None, body: str = BODY, kind: str = "plain") -> str:
    """The message as the browser reads it: accents in an 8-bit part are already text."""
    if encoding == "quoted-printable":
        body = quopri.encodestring(body.encode(charset or "utf-8")).decode()
    elif encoding == "base64":
        body = base64.b64encode(body.encode(charset or "utf-8")).decode()
    lines = ["From: a@example.com", "To: b@example.com", "Subject: Café’s rent", "MIME-Version: 1.0",
             f"Content-Type: text/{kind}" + (f"; charset={charset}" if charset else "")]
    if encoding:
        lines.append(f"Content-Transfer-Encoding: {encoding}")
    return "\n".join([*lines, "", body, ""])


def _read(content: str) -> tuple[str, str]:
    head, body = ingest(DocumentInput(content=content, format=DocumentFormat.EMAIL)).split("\n\n", 1)
    return head, body.strip()


@pytest.mark.parametrize("charset", ["utf-8", "windows-1252", "us-ascii", "x-unknown", None])
@pytest.mark.parametrize("encoding", ["8bit", None])
def test_text_from_the_browser(charset, encoding):
    head, body = _read(_email(charset, encoding))
    assert body == BODY
    assert "Subject: Café’s rent" in head


@pytest.mark.parametrize("charset", ["utf-8", "windows-1252", None])
@pytest.mark.parametrize("encoding", ["quoted-printable", "base64"])
@pytest.mark.parametrize("upload", [str, lambda text: base64.b64encode(text.encode()).decode()], ids=["text", "bytes"])
def test_an_encoded_part_follows_its_label(charset, encoding, upload):
    assert _read(upload(_email(charset, encoding)))[1] == BODY


@pytest.mark.parametrize(
    ("label", "real"),
    [("utf-8", "utf-8"), ("windows-1252", "windows-1252"), (None, "utf-8"), (None, "windows-1252"),
     ("us-ascii", "utf-8")],
)
def test_the_files_own_bytes(label, real):
    source = _email(label, "8bit").replace("Café’s rent", "Rent").encode(real)
    assert _read(base64.b64encode(source).decode())[1] == BODY


def test_an_html_body_from_the_browser():
    assert _read(_email("utf-8", "8bit", f"<p>{BODY}</p>", "html"))[1] == BODY
