import base64
import io

import pytest

from app.models.document import DocumentFormat, DocumentInput
from app.services.ingestion.markdown_ingestor import MarkdownIngestor
from app.services.ingestion.pdf_ingestor import PDFIngestor
from app.services.ingestion.plain_text import PlainTextIngestor
from app.services.ingestion.registry import detect_format, ingest


class TestPlainTextIngestor:
    def test_ingest_returns_content(self):
        doc = DocumentInput(content="Hello world")
        ingestor = PlainTextIngestor()
        assert ingestor.ingest(doc) == "Hello world"

    def test_ingest_preserves_whitespace(self):
        doc = DocumentInput(content="Line 1\n\nLine 2")
        ingestor = PlainTextIngestor()
        assert ingestor.ingest(doc) == "Line 1\n\nLine 2"


class TestMarkdownIngestor:
    def test_preserves_identifiers_and_renders_labels(self):
        doc = DocumentInput(
            content=(
                "# Notice\nThe case_id and docket_ref use __bold__ and _emphasis_.\n\n"
                "[Read **order**](https://example.test/a_(b)) and "
                "![Final *order* `case_id`](order.png)."
            ),
            format=DocumentFormat.MARKDOWN,
        )
        assert MarkdownIngestor().ingest(doc) == (
            "Notice\nThe case_id and docket_ref use bold and emphasis.\n\n"
            "Read order and Final order case_id."
        )

    def test_preserves_literal_fenced_code(self):
        code = "\n  # literal_header\n    __literal__ **stars**  \n\n"
        doc = DocumentInput(content=f"```python\n{code}```", format=DocumentFormat.MARKDOWN)
        assert MarkdownIngestor().ingest(doc) == code


class TestFormatDetection:
    @pytest.mark.parametrize("filename,content,expected", [
        ("doc.txt", "", DocumentFormat.PLAIN_TEXT),
        ("readme.md", "", DocumentFormat.MARKDOWN),
        ("page.html", "", DocumentFormat.HTML),
        ("page.htm", "", DocumentFormat.HTML),
        ("file.pdf", "", DocumentFormat.PDF),
        ("file.docx", "", DocumentFormat.WORD),
        (None, "<html><body>Hi</body></html>", DocumentFormat.HTML),
        (None, "# Heading\n\nSome text", DocumentFormat.MARKDOWN),
        (None, "Just plain text.", DocumentFormat.PLAIN_TEXT),
    ])
    def test_format_detection(self, filename, content, expected):
        assert detect_format(filename, content) == expected


class TestIngestRegistry:
    def test_ingest_plain_text(self):
        doc = DocumentInput(content="test content", format=DocumentFormat.PLAIN_TEXT)
        assert ingest(doc) == "test content"

    def test_ingest_invalid_pdf_raises(self):
        doc = DocumentInput(content="test", format=DocumentFormat.PDF)
        with pytest.raises(Exception):
            ingest(doc)


# Minimal valid 1-page PDF with "Hello World" text
_MINI_PDF_B64 = (
    "JVBERi0xLjQKMSAwIG9iago8PCAvVHlwZSAvQ2F0YWxvZyAvUGFnZXMgMiAwIFIgPj4KZW5k"
    "b2JqCjIgMCBvYmoKPDwgL1R5cGUgL1BhZ2VzIC9LaWRzIFszIDAgUl0gL0NvdW50IDEgPj4K"
    "ZW5kb2JqCjMgMCBvYmoKPDwgL1R5cGUgL1BhZ2UgL1BhcmVudCAyIDAgUiAvTWVkaWFCb3gg"
    "WzAgMCA2MTIgNzkyXSAvQ29udGVudHMgNCAwIFIgL1Jlc291cmNlcyA8PCAvRm9udCA8PCAv"
    "RjEgNSAwIFIgPj4gPj4gPj4KZW5kb2JqCjQgMCBvYmoKPDwgL0xlbmd0aCA0NCA+PgpzdHJl"
    "YW0KQlQgL0YxIDEyIFRmIDEwMCA3MDAgVGQgKEhlbGxvIFdvcmxkKSBUaiBFVAplbmRzdHJl"
    "YW0KZW5kb2JqCjUgMCBvYmoKPDwgL1R5cGUgL0ZvbnQgL1N1YnR5cGUgL1R5cGUxIC9CYXNl"
    "Rm9udCAvSGVsdmV0aWNhID4+CmVuZG9iagp4cmVmCjAgNgowMDAwMDAwMDAwIDY1NTM1IGYg"
    "CjAwMDAwMDAwMDkgMDAwMDAgbiAKMDAwMDAwMDA1OCAwMDAwMCBuIAowMDAwMDAwMTE1MDAwMD"
    "AgbiAKMDAwMDAwMDI2NiAwMDAwMCBuIAowMDAwMDAwMzYwIDAwMDAwIG4gCnRyYWlsZXIKPDwg"
    "L1NpemUgNiAvUm9vdCAxIDAgUiA+PgpzdGFydHhyZWYKNDQxCiUlRU9G"
)


class TestPDFIngestor:
    """PDF text extraction via pypdf (pure-Python, BSD). PyMuPDF (AGPL) removed."""

    def test_ingest_extracts_text(self):
        doc = DocumentInput(content=_MINI_PDF_B64, filename="test.pdf")
        ingestor = PDFIngestor()
        text = ingestor.ingest(doc)
        assert "Hello World" in text

    def test_ingest_with_elements_returns_elements(self):
        doc = DocumentInput(content=_MINI_PDF_B64, filename="test.pdf")
        ingestor = PDFIngestor()
        text, elements = ingestor.ingest_with_elements(doc)
        assert "Hello World" in text
        assert len(elements) >= 1
        assert elements[0].page == 1

    def test_ingest_from_stream_without_pdf_extension(self):
        doc = DocumentInput(content=_MINI_PDF_B64, filename="test.bin")
        ingestor = PDFIngestor()
        text = ingestor.ingest(doc)
        assert "Hello World" in text

    @pytest.mark.parametrize("number_text", ["42", "\n42\n"], ids=["bare", "padded"])
    def test_ingest_with_elements_preserves_number_only_page(self, monkeypatch, number_text):
        doc = DocumentInput(content=_MINI_PDF_B64, filename="test.pdf")
        ingestor = PDFIngestor()
        pages = [(1, "First"), (2, number_text), (3, "second")]
        monkeypatch.setattr(ingestor, "_extract_pages_pypdf", lambda _: pages)

        text, elements = ingestor.ingest_with_elements(doc)

        assert text == f"First\n\n{number_text}\n\nsecond"
        assert [(element.page, element.text) for element in elements] == [
            (1, "First"),
            (2, "42"),
            (3, "second"),
        ]

    def test_ingest_with_elements_normalizes_text_around_empty_page(self, monkeypatch):
        doc = DocumentInput(content=_MINI_PDF_B64, filename="test.pdf")
        ingestor = PDFIngestor()
        pages = [
            (1, "A multi-\npage document.\n\nA second paragraph."),
            (2, ""),
            (3, "The final\npage."),
        ]
        monkeypatch.setattr(ingestor, "_extract_pages_pypdf", lambda _: pages)

        text, elements = ingestor.ingest_with_elements(doc)

        assert text == "A multipage document.\n\nA second paragraph.\n\n\n\nThe final page."
        assert [(element.page, element.text) for element in elements] == [
            (1, "A multipage document."),
            (1, "A second paragraph."),
            (3, "The final page."),
        ]


@pytest.mark.asyncio
class TestExtractEndpoint:
    """The /enrich/extract endpoint backs the upload UI: a base64 binary
    document in, readable plain text out (never the raw base64 blob)."""

    async def test_extract_pdf_returns_plain_text(self, client):
        r = await client.post(
            "/enrich/extract",
            json={"content": _MINI_PDF_B64, "filename": "test.pdf"},
        )
        assert r.status_code == 200
        body = r.json()
        assert "Hello World" in body["text"]
        assert body["format"] == "pdf"
        assert not body["text"].startswith("JVBER")  # not the base64 blob

    async def test_extract_passes_through_plain_text(self, client):
        r = await client.post(
            "/enrich/extract",
            json={"content": "Plain contract text.", "filename": "memo.txt"},
        )
        assert r.status_code == 200
        assert r.json()["text"] == "Plain contract text."

    async def test_extract_invalid_pdf_returns_422(self, client):
        r = await client.post(
            "/enrich/extract",
            json={"content": "not-a-real-base64-pdf", "filename": "broken.pdf"},
        )
        assert r.status_code == 422

    async def test_extract_html_strips_markup(self, client):
        html = (
            "<html><head><style>p{color:red}</style></head>"
            "<body><h1>Lease</h1><p>Tenant shall pay rent.</p></body></html>"
        )
        r = await client.post(
            "/enrich/extract", json={"content": html, "filename": "page.html"}
        )
        assert r.status_code == 200
        text = r.json()["text"]
        assert "Tenant shall pay rent." in text
        assert "<" not in text and "color:red" not in text  # tags + CSS gone

    async def test_extract_eml_parses_headers_and_body(self, client):
        eml = (
            "From: alice@example.com\nTo: bob@example.com\n"
            "Subject: Settlement Offer\nDate: Mon, 1 Jan 2024 10:00:00 -0000\n\n"
            "We propose to settle for $50,000.\n"
        )
        r = await client.post(
            "/enrich/extract", json={"content": eml, "filename": "mail.eml"}
        )
        assert r.status_code == 200
        text = r.json()["text"]
        assert "Subject: Settlement Offer" in text
        assert "We propose to settle for $50,000." in text

    async def test_extract_rtf_strips_control_codes(self, client):
        rtf = (
            r"{\rtf1\ansi\deff0 {\fonttbl {\f0 Times;}}"
            r"\f0\fs24 Arbitration shall occur in New York.\par}"
        )
        b64 = base64.b64encode(rtf.encode()).decode()
        r = await client.post(
            "/enrich/extract", json={"content": b64, "filename": "doc.rtf"}
        )
        assert r.status_code == 200
        text = r.json()["text"]
        assert "Arbitration shall occur in New York." in text
        assert "\\rtf" not in text and "fonttbl" not in text

    async def test_extract_docx_returns_paragraph_text(self, client):
        import io

        from docx import Document

        d = Document()
        d.add_paragraph("CONFIDENTIALITY AGREEMENT")
        d.add_paragraph("The Receiving Party shall protect Confidential Information.")
        buf = io.BytesIO()
        d.save(buf)
        b64 = base64.b64encode(buf.getvalue()).decode()
        r = await client.post(
            "/enrich/extract", json={"content": b64, "filename": "nda.docx"}
        )
        assert r.status_code == 200
        text = r.json()["text"]
        assert "CONFIDENTIALITY AGREEMENT" in text
        assert "Confidential Information" in text

    async def test_extract_markdown_strips_formatting(self, client):
        md = "# Master Agreement\n\nAcme **Corp** agrees to *indemnify* Beta LLC."
        r = await client.post(
            "/enrich/extract", json={"content": md, "filename": "note.md"}
        )
        assert r.status_code == 200
        assert r.json()["text"] == "Master Agreement\n\nAcme Corp agrees to indemnify Beta LLC."

    async def test_extract_markdown_preserves_literal_text_and_boundaries(self, client):
        md = (
            "See [order_id](order.md) and ![case_file](case.png).\n\n"
            "- First item\n  - Nested item\n- Last item\n\n"
            "~~~text\n# literal_header\n  _literal_ **stars**\n~~~\n\n"
            "1. Next step\n2. Final step"
        )
        r = await client.post(
            "/enrich/extract", json={"content": md, "filename": "note.md"}
        )
        assert r.status_code == 200
        assert r.json() == {
            "text": (
                "See order_id and case_file.\n\nFirst item\nNested item\nLast item\n\n"
                "# literal_header\n  _literal_ **stars**\n\n1. Next step\n2. Final step"
            ),
            "format": "markdown",
            "filename": "note.md",
        }


class TestWordSdtContentControls:
    """Regression for B2: body text wrapped in <w:sdt> content controls.

    python-docx ``document.paragraphs`` does not descend into
    ``w:sdt``/``w:sdtContent``, so such documents used to extract 0 chars and
    the pipeline mis-detected the raw ZIP bytes as plain text. Damien's Trial
    Advocacy chapters wrap their body in content controls.
    """

    def _make_sdt_docx(self, text: str) -> str:
        from docx import Document
        from docx.oxml import OxmlElement

        d = Document()
        para = d.add_paragraph(text)
        body = d.element.body
        p_elem = para._p
        sdt = OxmlElement("w:sdt")
        sdt_content = OxmlElement("w:sdtContent")
        body.replace(p_elem, sdt)
        sdt.append(sdt_content)
        sdt_content.append(p_elem)  # paragraph now lives inside the content control
        buf = io.BytesIO()
        d.save(buf)
        return base64.b64encode(buf.getvalue()).decode()

    def test_word_ingestor_reads_sdt_wrapped_text(self):
        from app.models.document import DocumentInput
        from app.services.ingestion.word_ingestor import WordIngestor

        b64 = self._make_sdt_docx("Impeach the witness with the prior inconsistent statement.")
        text = WordIngestor().ingest(DocumentInput(content=b64))
        assert "Impeach the witness with the prior inconsistent statement." in text

    async def test_extract_route_reads_sdt_wrapped_text(self, client):
        b64 = self._make_sdt_docx("Object to leading questions on direct examination.")
        r = await client.post(
            "/enrich/extract", json={"content": b64, "filename": "chapter.docx"}
        )
        assert r.status_code == 200
        assert "Object to leading questions on direct examination." in r.json()["text"]


class TestWordNestedParagraphs:
    """Regression: text boxes / nested w:p must not double-count (B2 review)."""

    def _make_nested_p_docx(self, outer: str, nested: str) -> str:
        from docx import Document
        from docx.oxml import OxmlElement

        d = Document()
        para = d.add_paragraph(outer)
        # Inject a nested <w:p> (as a text box would) inside the outer paragraph.
        nested_p = OxmlElement("w:p")
        r = OxmlElement("w:r")
        t = OxmlElement("w:t")
        t.text = nested
        r.append(t)
        nested_p.append(r)
        para._p.append(nested_p)
        buf = io.BytesIO()
        d.save(buf)
        return base64.b64encode(buf.getvalue()).decode()

    def test_nested_paragraph_text_appears_exactly_once(self):
        from app.models.document import DocumentInput
        from app.services.ingestion.word_ingestor import WordIngestor

        b64 = self._make_nested_p_docx("OUTER_TEXT", "TEXTBOX_TEXT")
        text = WordIngestor().ingest(DocumentInput(content=b64))
        assert text.count("TEXTBOX_TEXT") == 1
        assert text.count("OUTER_TEXT") == 1
        # And the two are not glued together into one token.
        assert "OUTER_TEXTTEXTBOX_TEXT" not in text

    @pytest.mark.parametrize(
        "choice_has_text_box", [True, False], ids=["paired", "fallback-only"]
    )
    def test_text_box_alternate_content_appears_once(self, choice_has_text_box):
        """Recover VML text when the choice drawing has no text box."""
        from docx import Document
        from lxml import etree

        from app.models.document import DocumentInput
        from app.services.ingestion.word_ingestor import WordIngestor

        w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
        mc = "http://schemas.openxmlformats.org/markup-compatibility/2006"
        box = '<w:txbxContent><w:p><w:r><w:t>TEXTBOX_TEXT</w:t></w:r></w:p></w:txbxContent>'
        choice = box if choice_has_text_box else ""
        run = (
            f'<w:r xmlns:w="{w}" xmlns:mc="{mc}" xmlns:v="urn:schemas-microsoft-com:vml">'
            "<mc:AlternateContent>"
            f'<mc:Choice Requires="wps"><w:drawing>{choice}</w:drawing></mc:Choice>'
            f"<mc:Fallback><w:pict><v:shape><v:textbox>{box}</v:textbox></v:shape>"
            "</w:pict></mc:Fallback>"
            "</mc:AlternateContent></w:r>"
        )
        d = Document()
        d.add_paragraph("OUTER_TEXT")._p.append(etree.fromstring(run))
        buf = io.BytesIO()
        d.save(buf)
        b64 = base64.b64encode(buf.getvalue()).decode()
        text = WordIngestor().ingest(DocumentInput(content=b64))
        assert text.count("OUTER_TEXT") == 1
        assert text.count("TEXTBOX_TEXT") == 1
