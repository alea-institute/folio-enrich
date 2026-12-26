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


_REMOVED = re.compile(r"\\(?:deleted|mvf|v)(?![a-zA-Z])(?!0(?![0-9]))")
_RTF_TOKEN = re.compile(
    r"\\(?P<word>[a-zA-Z]+)(?P<number>-?[0-9]+)? ?"
    r"|\\'[0-9a-fA-F]{2}|\\[^a-zA-Z]|(?P<brace>[{}])|[^\\{}]+"
)
# Control words that print a character. Every other one is layout or formatting.
_CHARACTER_WORDS = {
    "u", "tab", "emdash", "endash", "emspace", "enspace", "qmspace", "bullet",
    "lquote", "rquote", "ldblquote", "rdblquote",
}


def _drop_removed_text(rtf: str) -> str:
    """Leave out tracked deletions, the old place of moved text, and hidden text.

    striprtf prints all three, so a redline read as both versions at once. A
    setting lasts until the end of its group, or until the same word with a 0.
    """
    if not _REMOVED.search(rtf):
        return rtf
    out: list[str] = []
    off: frozenset[str] = frozenset()  # the settings that now leave text out
    outer: list[frozenset[str]] = []
    for token in _RTF_TOKEN.finditer(rtf):
        word, brace = token["word"], token["brace"]
        if brace == "{":
            outer.append(off)
        elif brace == "}":
            off = outer.pop() if outer else frozenset()
        elif word in ("deleted", "mvf", "v"):
            off = off - {word} if token["number"] == "0" else off | {word}
            continue
        elif word == "plain":
            off -= {"v"}  # It resets the font's settings, but not a revision.
        elif off and (word is None or word in _CHARACTER_WORDS):
            continue
        out.append(token[0])
    return "".join(out)


# The number that a word processor writes before a list item or a heading.
_LIST_TEXT = re.compile(r"\{\\(?:listtext|pntext)(?![a-zA-Z])((?:[^{}\\]|\\.)*)\}", re.DOTALL)
# A symbol font draws a bullet from a plain letter, such as "o" or "q".
_LETTER_BULLET = re.compile(r"[a-zA-Z]")
_NUMBER_START, _NUMBER_END = "\x01", "\x02"
_NUMBERED_LINE = re.compile(f"{_NUMBER_START}([^{_NUMBER_END}]*){_NUMBER_END}[ \\t]*(\n|$)?")


def _mark_list_numbers(rtf: str) -> str:
    """Keep the list numbers, which striprtf drops, between two marks. A bullet stays out."""
    def mark(match: re.Match[str]) -> str:
        tokens = list(_RTF_TOKEN.finditer(match[1]))
        if not any(char.isalnum() for token in tokens if token[0][0] != "\\" for char in token[0]):
            return ""
        number = "".join(token[0] for token in tokens if token["word"] in (None, "u")).strip()
        return "" if _LETTER_BULLET.fullmatch(number) else f"{_NUMBER_START}{number}{_NUMBER_END}"

    return _LIST_TEXT.sub(mark, rtf.replace(_NUMBER_START, "").replace(_NUMBER_END, ""))


def _place_list_numbers(text: str) -> str:
    """Put a space after each number, and drop one whose item has no text left."""
    return _NUMBERED_LINE.sub(lambda match: "" if match[2] is not None else f"{match[1]} ", text)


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

    rtf = _mark_list_numbers(_drop_removed_text(rtf))
    return _place_list_numbers(rtf_to_text(_cells_to_lines(_notes_to_end(rtf))))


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
