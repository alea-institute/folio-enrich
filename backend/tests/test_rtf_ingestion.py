"""Tests for RTF ingestion."""

import base64

import pytest

from app.models.document import DocumentFormat, DocumentInput
from app.services.ingestion.registry import (
    detect_format,
    get_ingestor,
    ingest,
    ingest_with_elements,
)


class TestRTFIngestion:
    def test_rtf_format_enum(self):
        assert DocumentFormat.RTF == "rtf"

    def test_rtf_ingestor_simple(self):
        content = r"{\rtf1\ansi\ansicpg1252 Café\par Hello World.}"
        doc = DocumentInput(content=content, format=DocumentFormat.RTF)
        text, _ = ingest_with_elements(doc)
        assert text == "Café\nHello World."

    def test_rtf_registered_in_registry(self):
        ingestor = get_ingestor(DocumentFormat.RTF)
        assert ingestor is not None

    def test_detect_format_rtf(self):
        fmt = detect_format("document.rtf", "")
        assert fmt == DocumentFormat.RTF

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param(
                b"{\\rtf1\\ansi\\ansicpg1252 Caf\xe9 \x96 \x80}",
                "Café – €",
                id="literal-windows-1252",
            ),
            pytest.param(
                b"{\\rtf1\\ansi\\ansicpg932 " + "表".encode("cp932") + b"}",
                "表",
                id="literal-windows-932",
            ),
            pytest.param(
                b"{\\rtf1\\ansi Caf\xe9}",
                "Café",
                id="default-windows-1252",
            ),
            pytest.param(
                b"{\\rtf1\\ansi\\ansicpg99999 Caf\xc3\xa9}",
                "Café",
                id="unknown-code-page",
            ),
            pytest.param(
                rb"{\rtf1\ansi\ansicpg1252 Caf\'e9\par\uc1 \u937?}",
                "Café\nΩ",
                id="hex-escape-and-unicode",
            ),
            pytest.param(
                rb"{\rtf1\ansi\uc1 \u-10179?\u-8704?}",
                "😀",
                id="supplementary-unicode",
            ),
        ],
    )
    def test_rtf_upload(self, source, expected):
        filename = "document.rtf"
        content = base64.b64encode(source).decode("ascii")
        fmt = detect_format(filename, content)
        assert fmt == DocumentFormat.RTF

        doc = DocumentInput(content=content, format=fmt, filename=filename)
        text, _ = ingest_with_elements(doc)
        assert text == expected

    @pytest.mark.parametrize("filename", [None, "document.unknown"])
    def test_rtf_upload_without_recognized_extension(self, filename):
        source = rb"{\rtf1\ansi First paragraph.\par Second paragraph.}"
        content = base64.b64encode(source).decode("ascii")
        fmt = detect_format(filename, content)
        assert fmt == DocumentFormat.RTF

        doc = DocumentInput(content=content, format=fmt, filename=filename)
        assert ingest(doc) == "First paragraph.\nSecond paragraph."

    def test_ordinary_base64_is_plain_text(self):
        content = base64.b64encode(b"An ordinary string.").decode("ascii")
        assert detect_format(None, content) == DocumentFormat.PLAIN_TEXT

    def test_plain_text_with_rtf_filename_preserves_line_breaks(self):
        filename = "document.rtf"
        content = "Café\r\n\r\nSecond paragraph.\n"
        detected = detect_format(filename, content)
        assert detected == DocumentFormat.PLAIN_TEXT

        for fmt in (detected, DocumentFormat.RTF):
            doc = DocumentInput(content=content, format=fmt, filename=filename)
            text, _ = ingest_with_elements(doc)
            assert text == content
