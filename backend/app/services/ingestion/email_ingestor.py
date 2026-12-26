from __future__ import annotations

import base64
import binascii
import codecs
import email
import email.policy
import quopri
import re
from collections.abc import Iterator
from email.message import EmailMessage

from app.models.document import DocumentInput, TextElement
from app.services.ingestion.base import IngestorBase
from app.services.ingestion.html_ingestor import extract_html_text

# Headers carried into the document text, in reading order.
KEPT_HEADERS = ("From", "To", "Cc", "Bcc", "Subject", "Date")

# A part's opening line: the boundary that the message's own header got wrong.
_PART_START = re.compile(rb'^--([^\r\n"\\]{1,70}?)[ \t]*\r?\n(?=Content-)', re.MULTILINE | re.IGNORECASE)
# How much of a file's attached messages to parse again, in bytes: this many times the
# file, and at least this much. What is left goes into the text as it stands.
_PARSE_AGAIN_TIMES, _PARSE_AGAIN_LEAST = 4, 8_000_000
# Attached files that hold a signature's code, and nothing to read.
_SIGNATURES = {"application/pkcs7-signature", "application/x-pkcs7-signature", "application/pgp-signature"}
# A notice names this many attachments, and counts the rest.
_NAMED = 10
_HTML_START = re.compile(r"\s*<(?:!doctype|html|body|div|p|table)\b", re.IGNORECASE)


class EmailIngestor(IngestorBase):
    """Extract plain text from EML and MSG email files."""

    def ingest(self, doc: DocumentInput) -> str:
        return self.ingest_with_notices(doc)[0]

    def ingest_with_notices(self, doc: DocumentInput) -> tuple[str, list[TextElement], list[str]]:
        unread: list[str] = []
        text = self._ingest(doc, unread)
        return text, [], [_unread_notice(unread)] if unread else []

    def _ingest(self, doc: DocumentInput, unread: list[str]) -> str:
        """Return the text, and add the name of each attached file to *unread*."""
        content = doc.content
        filename = (doc.filename or "").lower()

        if filename.endswith(".msg"):
            return self._ingest_msg(content, unread)
        else:
            # Default: EML format (RFC 2822)
            return self._ingest_eml(content, unread)

    def _ingest_eml(self, content: str, unread: list[str]) -> str:
        """Parse EML using stdlib email module."""
        # Content may be base64-encoded raw bytes or the EML text directly.
        # Lenient b64decode drops non-alphabet chars, so raw RFC 822 text often
        # "decodes" into garbage; decode strictly and keep only real headers.
        raw_eml = _decode_b64_eml(content)
        source = content.encode("utf-8", "replace") if raw_eml is None else raw_eml
        # Each message comes before the ones attached to it. A loop, because a long
        # thread of forwarded messages is deeper than Python's calls can go.
        texts = []
        allowance = len(source) + max(_PARSE_AGAIN_TIMES * len(source), _PARSE_AGAIN_LEAST)
        waiting: list[tuple[EmailMessage | None, bytes, bool]] = [(None, source, raw_eml is None)]
        while waiting:
            msg, source, decoded = waiting.pop()
            if msg is None:
                allowance -= len(source)
                msg = _parse(source) if allowance >= 0 else None
            if msg is None:
                texts.append(source.decode("utf-8", "replace") if decoded else _decode_unlabeled(source))
                continue
            texts.append(self._message_text(msg, source, unread, decoded=decoded))
            waiting.extend(reversed([
                (attached, own_source, decoded and not encoded)
                for attached, own_source, encoded in _attached_messages(msg)
            ]))
        return _join_messages(texts)

    def _message_text(self, msg: EmailMessage, source: bytes, unread: list[str], *, decoded: bool) -> str:
        """The headers and body of one message. *source* is empty when it is part of another's."""
        parts = []

        # Add headers
        for header in KEPT_HEADERS:
            value = _header_text(msg, header)
            if value:
                parts.append(f"{header}: {value}")

        if parts:
            parts.append("")  # blank line separator

        # Extract body text
        body = msg.get_body(preferencelist=("plain", "html"))
        unread.extend(_unread_files(msg, body))
        if body is not None:
            body_content = _body_text(body, decoded=decoded)
            if body.get_content_type() == "text/html":
                body_content = extract_html_text(body_content)
            else:
                body_content = _join_quoted_lines(body_content)
            parts.append(body_content)
        elif msg.get_content_maintype() == "multipart" and isinstance(msg.get_payload(), str):
            # A multipart message whose boundary is missing or wrong has no
            # parts. Take everything after the headers, from the source, because
            # the parser has already replaced any accented bytes.
            rest = re.split(rb"\r?\n\r?\n", source or msg.as_bytes(), maxsplit=1)[-1]
            opening = _PART_START.search(rest)
            if opening:
                # Read the parts, or their headers and encoded files would be text.
                header = b'Content-Type: multipart/mixed; boundary="' + opening[1] + b'"\n\n'
                inner = _parse(header + rest)
                part = None if inner is None else inner.get_body(preferencelist=("plain", "html"))
                unread.extend([] if inner is None else _unread_files(inner, part))
                text = "" if part is None else _body_text(part, decoded=decoded)
                is_html = part is not None and part.get_content_type() == "text/html"
            else:
                text = _decode_unlabeled(rest)
                is_html = _HTML_START.match(text)
            if text.strip():
                parts.append(extract_html_text(text) if is_html else _join_quoted_lines(text))

        return "\n".join(parts)

    def _ingest_msg(self, content: str, unread: list[str]) -> str:
        """Parse Outlook ``.msg`` files via ``olefile`` (BSD).

        A ``.msg`` file is an OLE2 compound document whose MAPI properties live
        in named streams. We read the few properties we need directly, avoiding
        the GPL-3.0 ``extract-msg`` dependency (folio-enrich is MIT).
        """
        import base64
        import io

        try:
            import olefile
        except ImportError:  # pragma: no cover - dependency is declared
            raise ImportError("olefile is required for .msg ingestion.")

        # MSG files are binary — decode from base64.
        msg_bytes = base64.b64decode(content)

        with olefile.OleFileIO(io.BytesIO(msg_bytes)) as ole:
            unread.extend(_msg_unread_files(ole))
            return _join_messages([self._msg_text(ole, folder) for folder in _msg_folders(ole)])

    def _msg_text(self, ole, folder: str) -> str:
        """The headers and body of the message whose properties are in *folder*."""
        sender = _msg_str(ole, "0C1A", folder)  # PidTagSenderName
        to = _msg_str(ole, "0E04", folder)  # PidTagDisplayTo
        cc = _msg_str(ole, "0E03", folder)  # PidTagDisplayCc
        subject = _msg_str(ole, "0037", folder)  # PidTagSubject
        date = _msg_date(ole, folder)  # PidTagClientSubmitTime
        body = _msg_str(ole, "1000", folder) or _msg_html_body(ole, folder)  # PidTagBody

        parts = []
        if sender:
            parts.append(f"From: {sender}")
        if to:
            parts.append(f"To: {to}")
        if cc:
            parts.append(f"Cc: {cc}")
        if subject:
            parts.append(f"Subject: {subject}")
        if date:
            parts.append(f"Date: {date}")
        if parts:
            parts.append("")
        if body:
            parts.append(_join_quoted_lines(body))
        return "\n".join(parts)


_QUOTED = re.compile(r"((?:>[ \t]?)+)(.*)")
_NEW_ITEM = re.compile(r"(?:[(\[]?(?:\d{1,3}|[a-zA-Z]|[ivxIVX]{1,5})[.)\]]|[-*\u2022\u2013\u2014])\s|(?:From|Sent|To|Cc|Date|Subject):")


def _join_quoted_lines(text: str) -> str:
    """Put each quoted paragraph on one line, so that no ">" stands inside a sentence.

    The ">" that begins the paragraph stays, because it shows who wrote it.
    """
    lines: list[list[str]] = []
    depth = above = 0  # the quoting depth of the line above, and its length in the file
    for line in text.split("\n"):
        quoted = _QUOTED.match(line.rstrip("\r"))
        if quoted is None:
            lines.append([line])
            depth = 0
            continue
        marks, words = quoted[1].count(">"), quoted[2].strip()
        # A mail program wraps a deep line anew, and marks its rest one level less deep.
        rest = marks < depth and (words[:1].islower() or above >= 60) and lines[-1][-1][-1] not in ".!?:;"
        if words and depth and (marks == depth and above >= 40 or rest) and not _NEW_ITEM.match(words):
            lines[-1].append(words)
            above = len(words) if marks == depth else 0
        else:
            lines.append([line.rstrip()])
            depth, above = (marks if words else 0), len(words)
    return "\n".join(map(" ".join, lines))


# An RFC 822 header line ("Field-Name: value"; names are printable ASCII) or
# an mbox "From " separator.
_HEADER_LINE = re.compile(rb"^(?:[!-9;-~]+:[ \t]?\S|From )")


def _decode_b64_eml(content: str) -> bytes | None:
    """Return the base64-decoded EML bytes, or None if *content* is raw text."""
    try:
        raw = base64.b64decode("".join(content.split()), validate=True)
    except (binascii.Error, ValueError):
        return None
    first_line = raw.lstrip(b"\r\n").split(b"\n", 1)[0]
    if not _HEADER_LINE.match(first_line):
        return None
    return raw


def _decode_unlabeled(raw: bytes) -> str:
    """Decode bytes whose charset is missing or unknown."""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def _body_text(part: EmailMessage, *, decoded: bool) -> str:
    """The part's text, even when its charset label is missing, unknown, or stale.

    *decoded* says that the upload came as text, so its accents were read once
    already. The label then describes only a part that is still encoded in ASCII.
    """
    raw = part.get_payload(decode=True)
    in_ascii = str(part.get("Content-Transfer-Encoding", "")).strip().lower() in ("quoted-printable", "base64")
    if decoded and not in_ascii:
        return raw.decode("utf-8", errors="replace")
    return _decode_labeled(raw, part.get_content_charset("us-ascii"))


# A label that mail programs put on text in a larger character set.
_WIDER = {"iso8859-1": "cp1252", "gb2312": "gb18030", "gbk": "gb18030", "euc_kr": "cp949", "shift_jis": "cp932"}
_EAST_ASIAN = ("gb", "hz", "big5", "cp9", "euc", "johab", "shift", "iso2022", "utf-16", "utf-32")


def _decode_labeled(raw: bytes, charset: str) -> str:
    """Decode *raw* as *charset*, unless its accents prove that label wrong."""
    if charset in ("us-ascii", "ascii"):  # An accent proves this label wrong.
        return _decode_unlabeled(raw)
    try:
        name = codecs.lookup(charset).name
        text = raw.decode(name, errors="replace")
        wider = raw.decode(_WIDER.get(name, name), errors="replace")
    except LookupError:
        return _decode_unlabeled(raw)
    if raw.isascii():
        return text
    if name.startswith("utf-8"):
        # One damaged byte must not cost the accents that do read well.
        damaged = text.count("\N{REPLACEMENT CHARACTER}")
        return raw.decode("cp1252", errors="replace") if damaged > sum(c > "\x7f" for c in text) / 2 else text
    if name.startswith(_EAST_ASIAN) and "\N{REPLACEMENT CHARACTER}" not in text:
        return text  # Two bytes of such text can also pass for UTF-8.
    try:
        return raw.decode("utf-8")  # Accents in another encoding almost never pass for this.
    except UnicodeDecodeError:
        return wider


_ENCODED_WORD = r"=\?[^?\s]+\?[bq]\?[^?\s]*\?="
_ENCODED_WORDS = re.compile(rf"{_ENCODED_WORD}(?:\s+{_ENCODED_WORD})*", re.IGNORECASE)


def _header_text(msg: EmailMessage, name: str) -> str:
    """The header's text, also when its accents are unlabeled or carry a wrong label."""
    source = next((str(value) for key, value in msg.raw_items() if key.lower() == name.lower()), "")
    # The parser keeps an unlabeled byte as a lone surrogate.
    fixed = _decode_unlabeled(source.encode("utf-8", "surrogateescape"))
    fixed = _ENCODED_WORDS.sub(_relabel, fixed)
    return str(msg.get(name, "") if fixed == source else msg.policy.header_fetch_parse(name, fixed))


def _relabel(words: re.Match[str]) -> str:
    """Encode a run of encoded words again as UTF-8, if a label in it is wrong."""
    runs: list[tuple[str, bytes]] = []
    for word in words[0].split():
        _, charset, encoding, payload, _ = word.split("?")
        charset = charset.split("*")[0].lower()
        try:
            data = (base64.b64decode(payload + "=" * (-len(payload) % 4)) if encoding in "bB"
                    else quopri.decodestring(payload.encode("ascii"), header=True))
        except ValueError:
            return words[0]
        # A character's bytes can be split between two words.
        if runs and runs[-1][0] == charset:
            data = runs.pop()[1] + data
        runs.append((charset, data))
    text = "".join(_decode_labeled(data, charset) for charset, data in runs)
    try:
        if text == "".join(data.decode(charset, errors="replace") for charset, data in runs):
            return words[0]
    except LookupError:
        pass
    return f"=?utf-8?b?{base64.b64encode(text.encode()).decode()}?="


def _parse(source: bytes) -> EmailMessage | None:
    """The message, or None when it holds more levels than Python's parser can follow."""
    try:
        return email.message_from_bytes(source, policy=email.policy.default)
    except RecursionError:
        return None


def _join_messages(texts: list[str]) -> str:
    """Put a blank line between a message and the ones attached to it."""
    texts = [text for text in texts if text.strip()] or [""]
    return "\n\n".join([*(text.rstrip("\r\n") for text in texts[:-1]), texts[-1]])


def _attached_messages(msg: EmailMessage) -> Iterator[tuple[EmailMessage | None, bytes, bool]]:
    """Yield each message attached to *msg*, or its source to parse, and whether it was encoded.

    Mail programs attach one as message/rfc822, or as a file named "*.eml". A
    message inside an attached one is left for that one's own turn.
    """
    if msg.get_content_type() == "message/rfc822" or not msg.is_multipart():
        return
    waiting = msg.get_payload()[::-1]
    while waiting:
        part = waiting.pop()
        encoded = str(part.get("Content-Transfer-Encoding", "")).strip().lower() in ("base64", "quoted-printable")
        if part.get_content_type() == "message/rfc822":
            attached = part.get_payload(0)
            source = None
            if encoded and not attached.is_multipart():
                # Encoding is against the standard here, so the parser took it for text.
                source = _decode_b64_eml(attached.as_bytes().decode("ascii", "replace"))
            yield (attached, b"", False) if source is None else (None, source, True)
        elif (part.get_filename() or "").lower().endswith(".eml"):
            yield None, part.get_payload(decode=True) or b"", encoded
        elif part.is_multipart():
            waiting.extend(reversed(part.get_payload()))


def _unread_files(msg: EmailMessage, body: EmailMessage | None) -> Iterator[str]:
    """Yield the name of each file attached to *msg*, other than the messages, which are read."""
    waiting = [msg]
    while waiting:
        part = waiting.pop()
        kind = part.get_content_type()
        name = part.get_filename()
        if part is body or kind == "message/rfc822" or kind in _SIGNATURES or (name or "").lower().endswith(".eml"):
            continue
        if part.is_multipart():
            waiting.extend(reversed(part.get_payload()))
        elif part.get_content_maintype() == "image" and part.get("Content-ID") and not part.is_attachment():
            continue  # A picture in the message's own text, such as a logo.
        elif name or part.is_attachment():
            yield name or ""


def _file_name(name: str) -> str:
    """One line without control characters, and short enough to read."""
    name = " ".join("".join(char if char.isprintable() else " " for char in name).split())
    if not name:
        return "one with no name"
    return f"“{name if len(name) <= 80 else name[:60] + '…' + name[-19:]}”"


def _unread_notice(files: list[str]) -> str:
    names = [_file_name(name) for name in files]
    if len(names) == 1:
        what = f"attachment {names[0]} was" if files[0].strip() else "attachment, which has no name, was"
        return f"The {what} not read. Upload it separately."
    if len(names) > _NAMED:
        names[_NAMED:] = [f"{len(names) - _NAMED} more"]
    listed = f"{', '.join(names[:-1])}{',' if len(names) > 2 else ''} and {names[-1]}"
    return f"{len(files)} attachments were not read: {listed}. Upload them separately."


def _msg_unread_files(ole) -> Iterator[str]:
    """Yield the name of each file attached to an Outlook message, or to one inside it."""
    messages = _msg_folders(ole)
    for folder in sorted(ole.listdir(streams=False, storages=True)):
        path = "/".join(folder) + "/"
        if not folder[-1].startswith("__attach_version1.0_") or f"{path}__substg1.0_3701000D/" in messages:
            continue
        if _msg_flag(ole, path, 0x7FFE000B) or _msg_flag(ole, path, 0x37140003) & 4:
            continue  # PidTagAttachmentHidden, or a picture in the message's own text.
        if (_msg_str(ole, "370E", path) or "").lower() in _SIGNATURES:  # PidTagAttachMimeTag
            continue
        # PidTagAttachLongFilename, PidTagAttachFilename, PidTagDisplayName
        yield next(filter(None, (_msg_str(ole, name, path) for name in ("3707", "3704", "3001"))), "")


def _msg_flag(ole, folder: str, tag: int) -> int:
    """A number or yes-or-no property of an attachment, or 0. See :func:`_msg_date` for the layout."""
    stream = f"{folder}__properties_version1.0"
    data = ole.openstream(stream).read() if ole.exists(stream) else b""
    for pos in range(8, len(data) - 15, 16):
        if int.from_bytes(data[pos:pos + 4], "little") == tag:
            return int.from_bytes(data[pos + 8:pos + 12], "little")
    return 0


def _msg_folders(ole) -> list[str]:
    """The folder of an Outlook message, then those of the messages attached to it."""
    return ["", *sorted(
        "/".join(folder) + "/" for folder in ole.listdir(streams=False, storages=True)
        if folder[-1] == "__substg1.0_3701000D"  # PidTagAttachDataObject
    )]


def _msg_html_body(ole, folder: str = "") -> str | None:
    """Text of an HTML-only message (PidTagHtml, PT_BINARY)."""
    stream = f"{folder}__substg1.0_10130102"
    if not ole.exists(stream):
        return None
    return extract_html_text(_decode_unlabeled(ole.openstream(stream).read())) or None


def _msg_str(ole, prop_id: str, folder: str = "") -> str | None:
    """Read a MAPI string property, preferring Unicode (``001F``) over ASCII (``001E``)."""
    for type_suffix, encoding in (("001F", "utf-16-le"), ("001E", "cp1252")):
        stream = f"{folder}__substg1.0_{prop_id}{type_suffix}"
        if ole.exists(stream):
            raw = ole.openstream(stream).read()
            try:
                value = raw.decode(encoding).rstrip("\x00").strip()
            except UnicodeDecodeError:
                continue
            return value or None
    return None


def _msg_date(ole, folder: str = "") -> str | None:
    """Best-effort ISO date from PidTagClientSubmitTime (0x0039, PT_SYSTIME).

    Fixed-width properties are stored 16 bytes each in the top-level
    ``__properties_version1.0`` stream (32-byte header, or 24 bytes in an attached
    message, then entries of
    ``[tag u32][flags u32][value u64]``). Returns ``None`` if absent/unparseable.
    """
    import datetime
    import struct

    stream = f"{folder}__properties_version1.0"
    if not ole.exists(stream):
        return None
    try:
        data = ole.openstream(stream).read()
        target_tag = 0x00390040  # id 0x0039 (submit time) | type 0x0040 (PT_SYSTIME)
        pos = 24 if folder else 32
        while pos + 16 <= len(data):
            tag = struct.unpack_from("<I", data, pos)[0]
            if tag == target_tag:
                filetime = struct.unpack_from("<Q", data, pos + 8)[0]
                if filetime:
                    epoch = datetime.datetime(1601, 1, 1, tzinfo=datetime.timezone.utc)
                    dt = epoch + datetime.timedelta(microseconds=filetime // 10)
                    return dt.isoformat()
                return None
            pos += 16
    except (struct.error, ValueError, OverflowError):
        return None
    return None
