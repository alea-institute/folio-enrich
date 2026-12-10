from __future__ import annotations

import base64
import binascii
import re

from app.models.document import DocumentInput
from app.services.ingestion.base import IngestorBase


_RTF_HEADER_CODE_PAGE = re.compile(
    rb"\{\\rtf[0-9]+(?:\s|\\[a-z]+-?[0-9]*)*?\\ansicpg([0-9]+)"
)
_SURROGATE_PAIR = re.compile(r"[\ud800-\udbff][\udc00-\udfff]")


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
            return rtf_to_text(content)

        try:
            source = base64.b64decode(content).lstrip()
        except (binascii.Error, ValueError):
            return content
        if not source.startswith(b"{\\rtf"):
            return content

        text = rtf_to_text(_decode_rtf_source(source))
        # striprtf emits separate UTF-16 code units for supplementary characters.
        return _SURROGATE_PAIR.sub(
            lambda pair: pair[0].encode("utf-16-le", "surrogatepass").decode("utf-16-le"),
            text,
        )
