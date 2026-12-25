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

_GROUP_OR_NOTE = re.compile(r"\\[^a-zA-Z]|(\\footnote(?![a-zA-Z]))|([{}])")


def _notes_to_end(rtf: str) -> str:
    """Move footnotes and endnotes after the body, as the Word ingestor does.

    striprtf drops both, because RTF stores a note inside the sentence that
    cites it.
    """
    body: list[str] = []
    notes: list[str] = []
    opened: list[int] = []  # start of each open group
    note: tuple[int, int, int] | None = None  # depth, group start, text start
    copied = 0
    for token in _GROUP_OR_NOTE.finditer(rtf):
        if token[1] and note is None and opened:
            note = (len(opened), opened[-1], token.end())
        elif token[2] == "{":
            opened.append(token.start())
        elif token[2] == "}" and opened:
            if note is not None and note[0] == len(opened):
                body.append(rtf[copied:note[1]])
                notes.append(rtf[note[2]:token.start()])
                copied, note = token.end(), None
            opened.pop()
            if not opened:  # the document's own closing brace
                body.append(rtf[copied:token.start()])
                body.extend(rf"\par {{\plain {text}}}" for text in notes)
                copied = token.start()
                break
    return "".join(body) + rtf[copied:]


def _decode_rtf_source(source: bytes) -> str:
    # Read the code page from the leading control words before decoding any text.
    code_page = _RTF_HEADER_CODE_PAGE.match(source)
    encoding = f"cp{code_page[1].decode('ascii')}" if code_page else "cp1252"
    try:
        return source.decode(encoding, errors="replace")
    except LookupError:
        # Match striprtf's fallback for an unknown code page.
        return source.decode("utf-8", errors="replace")


def _to_text(rtf: str) -> str:
    from striprtf.striprtf import rtf_to_text

    return rtf_to_text(_cells_to_lines(_notes_to_end(rtf)))


class RTFIngestor(IngestorBase):
    """Extract plain text from RTF documents using striprtf."""

    def ingest(self, doc: DocumentInput) -> str:
        content = doc.content
        if content.lstrip().startswith("{\\rtf"):
            return _join_surrogates(_to_text(content))

        try:
            source = base64.b64decode(content).lstrip()
        except (binascii.Error, ValueError):
            return content
        if not source.startswith(b"{\\rtf"):
            return content

        return _join_surrogates(_to_text(_decode_rtf_source(source)))
