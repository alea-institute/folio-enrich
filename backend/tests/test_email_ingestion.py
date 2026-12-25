"""Tests for Email ingestion."""

from base64 import b64encode
from email.message import EmailMessage

import pytest

from app.models.document import DocumentFormat, DocumentInput
from app.services.ingestion.registry import ingest


class TestEmailIngestion:
    def test_email_format_enum(self):
        assert DocumentFormat.EMAIL == "email"

    def test_eml_ingestor_accepts_pasted_text(self):
        eml_content = (
            "From: sender@example.com\r\n"
            "To: recipient@example.com\r\n"
            "Subject: Test Email\r\n"
            "Date: Mon, 1 Jan 2024 00:00:00 +0000\r\n"
            "Content-Type: text/plain; charset=iso-8859-1\r\n"
            "\r\n"
            "Café meeting\r\n"
        )
        doc = DocumentInput(
            content=eml_content,
            format=DocumentFormat.EMAIL,
        )
        text = ingest(doc)
        assert "sender@example.com" in text
        assert "Test Email" in text
        assert text.split("\n\n", 1)[1].strip() == "Café meeting"

    def test_eml_upload_preserves_8bit_windows_1252(self):
        raw_eml = (
            b"Subject: =?windows-1252?Q?Caf=E9_receipt?=\r\n"
            b"MIME-Version: 1.0\r\n"
            b"Content-Type: text/plain; charset=windows-1252\r\n"
            b"Content-Transfer-Encoding: 8bit\r\n"
            b"\r\n"
            b"Total: \x8010 at the caf\xe9\r\n"
        )
        doc = DocumentInput(
            content=b64encode(raw_eml).decode("ascii"),
            format=DocumentFormat.EMAIL,
            filename="receipt.eml",
        )

        assert ingest(doc).strip() == "Subject: Café receipt\n\nTotal: €10 at the café"

    @pytest.mark.parametrize("include_plain", [True, False], ids=["prefer-plain", "html-only"])
    def test_eml_upload_selects_quoted_printable_body(self, include_plain):
        message = EmailMessage()
        message["From"] = "sender@example.com"
        message["To"] = "recipient@example.com"
        message["Subject"] = "Alternatives"
        message["Date"] = "Mon, 01 Jan 2024 00:00:00 +0000"
        html = "<p>Long<em>word</em> at the <strong>café</strong> today.<br>Bring €10.</p>"
        if include_plain:
            message.set_content("Plain text: déjà vu.", charset="windows-1252", cte="quoted-printable")
            message.add_alternative(
                html, subtype="html", charset="windows-1252", cte="quoted-printable"
            )
        else:
            message.set_content(html, subtype="html", charset="windows-1252", cte="quoted-printable")
        doc = DocumentInput(
            content=b64encode(message.as_bytes()).decode("ascii"),
            format=DocumentFormat.EMAIL,
            filename="alternatives.eml",
        )

        expected_body = (
            "Plain text: déjà vu." if include_plain else "Longword at the café today.\nBring €10."
        )
        assert ingest(doc).rstrip("\r\n") == (
            "From: sender@example.com\n"
            "To: recipient@example.com\n"
            "Subject: Alternatives\n"
            "Date: Mon, 01 Jan 2024 00:00:00 +0000\n\n"
            f"{expected_body}"
        )

    def test_email_registered_in_registry(self):
        from app.services.ingestion.registry import get_ingestor

        ingestor = get_ingestor(DocumentFormat.EMAIL)
        assert ingestor is not None

    def test_detect_format_eml(self):
        from app.services.ingestion.registry import detect_format

        assert detect_format("message.eml", "") == DocumentFormat.EMAIL

    def test_detect_format_msg(self):
        from app.services.ingestion.registry import detect_format

        assert detect_format("message.msg", "") == DocumentFormat.EMAIL

    def test_msg_ingestor_parses_mapi_streams(self, monkeypatch):
        """.msg parsing via olefile: Unicode MAPI streams + submit-time date."""
        import base64
        import datetime
        import struct

        import olefile

        from app.services.ingestion.email_ingestor import EmailIngestor

        # MAPI string properties are stored as UTF-16-LE under the 001F type.
        streams = {
            "__substg1.0_0C1A001F": "Alice <alice@example.com>".encode("utf-16-le"),
            "__substg1.0_0E04001F": "Bob <bob@example.com>".encode("utf-16-le"),
            "__substg1.0_0037001F": "Quarterly report".encode("utf-16-le"),
            "__substg1.0_1000001F": "Please see the attached figures.".encode("utf-16-le"),
        }
        # Properties stream: 32-byte header + one PT_SYSTIME entry (submit time).
        dt = datetime.datetime(2026, 7, 6, 15, 30, tzinfo=datetime.timezone.utc)
        epoch = datetime.datetime(1601, 1, 1, tzinfo=datetime.timezone.utc)
        filetime = int((dt - epoch).total_seconds()) * 10_000_000
        streams["__properties_version1.0"] = b"\x00" * 32 + struct.pack(
            "<IIQ", 0x00390040, 0x06, filetime
        )

        monkeypatch.setattr(olefile, "OleFileIO", lambda *a, **k: _FakeOle(streams))

        doc = DocumentInput(
            content=base64.b64encode(b"ignored-by-fake-ole").decode(),
            format=DocumentFormat.EMAIL,
            filename="report.msg",
        )
        text = EmailIngestor().ingest(doc)

        assert "From: Alice <alice@example.com>" in text
        assert "To: Bob <bob@example.com>" in text
        assert "Subject: Quarterly report" in text
        assert "Please see the attached figures." in text
        assert "Date: 2026-07-06T15:30:00+00:00" in text

    def test_msg_ingestor_ascii_fallback(self, monkeypatch):
        """Falls back to the ASCII (001E / cp1252) stream when Unicode is absent."""
        import base64

        import olefile

        from app.services.ingestion.email_ingestor import EmailIngestor

        streams = {"__substg1.0_0037001E": "Café meeting".encode("cp1252")}
        monkeypatch.setattr(olefile, "OleFileIO", lambda *a, **k: _FakeOle(streams))

        doc = DocumentInput(
            content=base64.b64encode(b"x").decode(),
            format=DocumentFormat.EMAIL,
            filename="m.msg",
        )
        text = EmailIngestor().ingest(doc)
        assert "Subject: Café meeting" in text


class _FakeOle:
    """Minimal stand-in for ``olefile.OleFileIO`` driven by a name→bytes map."""

    def __init__(self, streams):
        self._streams = streams

    def exists(self, name):
        return name in self._streams

    def listdir(self, streams=True, storages=False):
        folders = {tuple(name.split("/")[:depth]) for name in self._streams for depth in range(1, name.count("/") + 1)}
        return [list(folder) for folder in folders] if storages else []

    def openstream(self, name):
        import io

        return io.BytesIO(self._streams[name])

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False
