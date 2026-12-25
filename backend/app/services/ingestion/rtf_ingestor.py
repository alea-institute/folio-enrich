from __future__ import annotations

import base64
import binascii
import re

from app.models.document import DocumentInput
from app.services.ingestion.base import IngestorBase


_RTF_HEADER_CODE_PAGE = re.compile(
    rb"\{\\rtf[0-9]+(?:\s|\\[a-z]+-?[0-9]*)*?\\ansicpg([0-9]+)"
)


def _join_surrogates(text: str) -> str:
    """Join the UTF-16 halves that striprtf emits for emoji and rare characters.

    A half without its partner becomes U+FFFD, since no store can encode it.
    """
    return text.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")

# A table cell's or row's end. The first branch steps over an escaped character,
# so the text "\\cell" stays.
_CELL_OR_ROW_END = re.compile(r"\\[^a-zA-Z]|\\(?:nest)?(cell|row)(?![a-zA-Z0-9-]) ?")


def _cells_to_lines(rtf: str) -> str:
    """Put each table cell on its own line, as the Word and HTML ingestors do.

    striprtf joins a row's cells with "|" and no space, which gives the splitter
    and the parser one long word.
    """
    return _CELL_OR_ROW_END.sub(
        lambda m: {None: m[0], "cell": r"\line ", "row": ""}[m[1]], rtf
    )


def _decode_rtf_source(source: bytes) -> str:
    # Read the code page from the leading control words before decoding any text.
    code_page = _RTF_HEADER_CODE_PAGE.match(source)
    encoding = f"cp{code_page[1].decode('ascii')}" if code_page else "cp1252"
    try:
        return source.decode(encoding, errors="replace")
    except LookupError:
        # Match striprtf's fallback for an unknown code page.
        return source.decode("utf-8", errors="replace")


class RTFIngestor(IngestorBase):
    """Extract plain text from RTF documents using striprtf."""

    def ingest(self, doc: DocumentInput) -> str:
        from striprtf.striprtf import rtf_to_text

        content = doc.content
        if content.lstrip().startswith("{\\rtf"):
            return _join_surrogates(rtf_to_text(_cells_to_lines(content)))

        try:
            source = base64.b64decode(content).lstrip()
        except (binascii.Error, ValueError):
            return content
        if not source.startswith(b"{\\rtf"):
            return content

        return _join_surrogates(rtf_to_text(_cells_to_lines(_decode_rtf_source(source))))
