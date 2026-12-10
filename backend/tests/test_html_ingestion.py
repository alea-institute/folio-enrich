import pytest

from app.models.document import DocumentFormat, DocumentInput
from app.services.ingestion.html_ingestor import HTMLIngestor
from app.services.ingestion.markdown_ingestor import MarkdownIngestor


class TestHTMLIngestor:
    def test_strips_tags(self):
        doc = DocumentInput(
            content="<html><body><p>The court ruled.</p><p>Damages awarded.</p></body></html>",
            format=DocumentFormat.HTML,
        )
        ingestor = HTMLIngestor()
        text = ingestor.ingest(doc)
        assert "The court ruled." in text
        assert "Damages awarded." in text
        assert "<p>" not in text

    def test_removes_scripts_and_styles(self):
        doc = DocumentInput(
            content=(
                "<html><head><title>Hidden title</title><style>body{}</style></head>"
                "<body><p>Keep<script>alert('x')</script> this<style>p{}</style>."
                "</p></body></html>"
            ),
            format=DocumentFormat.HTML,
        )
        text, elements = HTMLIngestor().ingest_with_elements(doc)
        assert (text, [element.text for element in elements]) == ("Keep this.", ["Keep this."])

    @pytest.mark.parametrize(
        ("html", "expected"),
        [
            ("<p>The <em>court</em> ruled.</p>", "The court ruled."),
            ("<p>Re<em>con</em>sidered.</p>", "Reconsidered."),
            ('<p>Read <a href="/opinion">the opinion</a>, then reply.</p>',
             "Read the opinion, then reply."),
            ("<p>First\n  <strong>line</strong><br>Second line.</p>", "First line\nSecond line."),
            ("<p>Keep&nbsp;<b>together</b>.</p>", "Keep\u00a0together."),
        ],
    )
    def test_inline_text(self, html, expected):
        doc = DocumentInput(content=html, format=DocumentFormat.HTML)
        text, elements = HTMLIngestor().ingest_with_elements(doc)
        assert (text, [element.text for element in elements]) == (expected, [expected])

    def test_preserves_preformatted_whitespace(self):
        doc = DocumentInput(
            content=(
                "<p>  Before\n   the example.  </p>\n"
                '<pre><code><span class="keyword">if</span> ready:\n'
                '\t  <span class="call">start</span>()  \n\n'
                "    finish()\n</code></pre>\n"
                "<p>  After\n   the example.  </p>"
            ),
            format=DocumentFormat.HTML,
        )
        ingestor = HTMLIngestor()
        expected = (
            "Before the example.\nif ready:\n\t  start()  \n\n"
            "    finish()\nAfter the example."
        )

        text, elements = ingestor.ingest_with_elements(doc)

        assert ingestor.ingest(doc) == text == expected
        assert [(element.element_type, element.text) for element in elements] == [
            ("paragraph", "Before the example."),
            ("paragraph", "After the example."),
        ]

    def test_preserves_text_structure(self):
        doc = DocumentInput(
            content=(
                "<h1>The <em>title</em></h1><p>First paragraph.</p>"
                "<div>Before<div>Nested block.</div>After<p>Second paragraph.</p></div>"
            ),
            format=DocumentFormat.HTML,
        )
        text, elements = HTMLIngestor().ingest_with_elements(doc)
        assert text == "The title\nFirst paragraph.\nBefore\nNested block.\nAfter\nSecond paragraph."
        assert [(element.element_type, element.text, element.section_path) for element in elements] == [
            ("heading", "The title", ["The title"]),
            ("paragraph", "First paragraph.", ["The title"]),
            ("paragraph", "Second paragraph.", ["The title"]),
        ]


class TestMarkdownIngestor:
    def test_strips_headers(self):
        doc = DocumentInput(content="# Title\n\nSome content.", format=DocumentFormat.MARKDOWN)
        ingestor = MarkdownIngestor()
        text = ingestor.ingest(doc)
        assert "Title" in text
        assert "#" not in text

    def test_strips_bold_italic(self):
        doc = DocumentInput(content="This is **bold** and *italic*.", format=DocumentFormat.MARKDOWN)
        ingestor = MarkdownIngestor()
        text = ingestor.ingest(doc)
        assert "bold" in text
        assert "italic" in text
        assert "**" not in text
        assert text.count("*") == 0

    def test_strips_links(self):
        doc = DocumentInput(content="Visit [example](https://example.com).", format=DocumentFormat.MARKDOWN)
        ingestor = MarkdownIngestor()
        text = ingestor.ingest(doc)
        assert "example" in text
        assert "https://" not in text

    def test_strips_list_markers(self):
        doc = DocumentInput(content="- Item 1\n- Item 2\n1. Numbered", format=DocumentFormat.MARKDOWN)
        ingestor = MarkdownIngestor()
        text = ingestor.ingest(doc)
        assert "Item 1" in text
        assert "Numbered" in text
