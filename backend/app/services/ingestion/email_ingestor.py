from __future__ import annotations

import base64
import binascii
import email
import email.policy
import re
from collections.abc import Iterator
from email.message import EmailMessage

from app.models.document import DocumentInput
from app.services.ingestion.base import IngestorBase
from app.services.ingestion.html_ingestor import extract_html_text

# Headers carried into the document text, in reading order.
KEPT_HEADERS = ("From", "To", "Cc", "Bcc", "Subject", "Date")

# A part's opening line: the boundary that the message's own header got wrong.
_PART_START = re.compile(rb'^--([^\r\n"\\]{1,70}?)[ \t]*\r?\n(?=Content-)', re.MULTILINE | re.IGNORECASE)
_HTML_START = re.compile(r"\s*<(?:!doctype|html|body|div|p|table)\b", re.IGNORECASE)


class EmailIngestor(IngestorBase):
    """Extract plain text from EML and MSG email files."""

    def ingest(self, doc: DocumentInput) -> str:
        content = doc.content
        filename = (doc.filename or "").lower()

        if filename.endswith(".msg"):
            return self._ingest_msg(content)
        else:
            # Default: EML format (RFC 2822)
            return self._ingest_eml(content)

    def _ingest_eml(self, content: str) -> str:
        """Parse EML using stdlib email module."""
        # Content may be base64-encoded raw bytes or the EML text directly.
        # Lenient b64decode drops non-alphabet chars, so raw RFC 822 text often
        # "decodes" into garbage; decode strictly and keep only real headers.
        raw_eml = _decode_b64_eml(content)
        source = content.encode("utf-8", "replace") if raw_eml is None else raw_eml
        return self._message_text(_parse(source), source, decoded=raw_eml is None)

    def _message_text(self, msg: EmailMessage, source: bytes | None, *, decoded: bool, files: int = 0) -> str:
        """The headers and body of a message, then those of each message attached to it.

        *source* is absent for a message that was parsed as part of another one.
        *files* counts the attached files that this message sits in.
        """
        parts = []

        # Add headers
        for header in KEPT_HEADERS:
            value = msg.get(header, "")
            if value:
                parts.append(f"{header}: {value}")

        if parts:
            parts.append("")  # blank line separator

        # Extract body text
        body = msg.get_body(preferencelist=("plain", "html"))
        if body is not None:
            body_content = _body_text(body, decoded=decoded)
            if body.get_content_type() == "text/html":
                body_content = extract_html_text(body_content)
            parts.append(body_content)
        elif msg.get_content_maintype() == "multipart" and isinstance(msg.get_payload(), str):
            # A multipart message whose boundary is missing or wrong has no
            # parts. Take everything after the headers, from the source, because
            # the parser has already replaced any accented bytes.
            rest = re.split(rb"\r?\n\r?\n", msg.as_bytes() if source is None else source, maxsplit=1)[-1]
            opening = _PART_START.search(rest)
            if opening:
                # Read the parts, or their headers and encoded files would be text.
                header = b'Content-Type: multipart/mixed; boundary="' + opening[1] + b'"\n\n'
                inner = email.message_from_bytes(header + rest, policy=email.policy.default)
                part = inner.get_body(preferencelist=("plain", "html"))
                text = "" if part is None else _body_text(part, decoded=decoded)
                is_html = part is not None and part.get_content_type() == "text/html"
            else:
                text = _decode_unlabeled(rest)
                is_html = _HTML_START.match(text)
            if text.strip():
                parts.append(extract_html_text(text) if is_html else text)

        texts = ["\n".join(parts)]
        for attached, own_source, encoded in _attached_messages(msg, files < _MOST_NESTED_FILES):
            texts.append(self._message_text(
                attached, own_source, decoded=decoded and not encoded, files=files + (own_source is not None),
            ))
        return _join_messages(texts)

    def _ingest_msg(self, content: str) -> str:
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
            parts.append(body)
        return "\n".join(parts)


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
    charset = part.get_content_charset("us-ascii")
    if charset in ("us-ascii", "ascii"):  # An accent proves this label wrong.
        return _decode_unlabeled(raw)
    try:
        return raw.decode(charset, errors="replace")
    except LookupError:
        return _decode_unlabeled(raw)


def _join_messages(texts: list[str]) -> str:
    """Put a blank line between a message and the ones attached to it."""
    texts = [text for text in texts if text.strip()] or [""]
    return "\n\n".join([*(text.rstrip("\r\n") for text in texts[:-1]), texts[-1]])


# A file inside a file is parsed again at each level, so a crafted email could take
# minutes. The standard form is parsed once, with the email itself, and has no limit.
_MOST_NESTED_FILES = 10


def _parse(source: bytes) -> EmailMessage:
    return email.message_from_bytes(source, policy=email.policy.default)


def _attached_messages(msg: EmailMessage, read_files: bool) -> Iterator[tuple[EmailMessage, bytes | None, bool]]:
    """Yield each message attached to *msg*, its source if it was a file, and whether that was encoded.

    Mail programs attach one as message/rfc822, or as a file named "*.eml". A
    message inside an attached one is left for that one's own turn.
    """
    if msg.get_content_type() == "message/rfc822" or not msg.is_multipart():
        return
    for part in msg.get_payload():
        encoded = str(part.get("Content-Transfer-Encoding", "")).strip().lower() in ("base64", "quoted-printable")
        if part.get_content_type() == "message/rfc822":
            attached = part.get_payload(0)
            # Encoding is against the standard here, so the parser took it for text.
            source = _decode_b64_eml(attached.as_bytes().decode("ascii", "replace")) if encoded and read_files else None
            yield (attached, None, False) if source is None else (_parse(source), source, True)
        elif (part.get_filename() or "").lower().endswith(".eml"):
            if read_files:
                source = part.get_payload(decode=True) or b""
                yield _parse(source), source, encoded
        else:
            yield from _attached_messages(part, read_files)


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
