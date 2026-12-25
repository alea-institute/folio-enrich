"""A message attached to an email is read, after the email's own text."""

import base64
from email.message import EmailMessage

import pytest

from app.models.document import DocumentFormat, DocumentInput
from app.services.ingestion import email_ingestor
from app.services.ingestion.registry import ingest
from tests.test_email_ingestion import _FakeOle

NOTICE = "The tenant’s breach of contract, at the café, ended the lease."


def _mail(subject: str, body: str, *, cte: str = "8bit") -> EmailMessage:
    message = EmailMessage()
    message["From"], message["To"], message["Subject"] = "a@example.com", "b@example.com", subject
    message.set_content(body, cte=cte)
    return message


def _read(message: EmailMessage, *, as_text: bool = False) -> str:
    source = message.as_bytes()
    content = source.decode() if as_text else base64.b64encode(source).decode()
    text = ingest(DocumentInput(content=content, format=DocumentFormat.EMAIL))
    return "\n".join(line.rstrip() for line in text.splitlines())


@pytest.mark.parametrize("as_text", [False, True], ids=["bytes", "text"])
@pytest.mark.parametrize("cte", ["8bit", "quoted-printable", "base64"])
def test_a_forwarded_message(as_text, cte):
    outer = _mail("Fwd: Notice", "See the attached notice.")
    outer.add_attachment(_mail("Notice", NOTICE, cte=cte))
    assert _read(outer, as_text=as_text) == (
        "From: a@example.com\nTo: b@example.com\nSubject: Fwd: Notice\n\nSee the attached notice.\n\n"
        f"From: a@example.com\nTo: b@example.com\nSubject: Notice\n\n{NOTICE}"
    )


@pytest.mark.parametrize("as_text", [False, True], ids=["bytes", "text"])
def test_an_eml_file(as_text):
    outer = _mail("Fwd", "Attached.")
    outer.add_attachment(_mail("Notice", NOTICE).as_bytes(), maintype="application", subtype="octet-stream",
                         filename="Notice.EML")
    assert _read(outer, as_text=as_text).endswith(f"Subject: Notice\n\n{NOTICE}")


def test_several_and_nested_messages_each_appear_once():
    middle = _mail("Middle", "Second text.")
    middle.add_attachment(_mail("Inner", "Third text."))
    outer = _mail("Outer", "First text.")
    outer.add_attachment(middle)
    outer.add_attachment(_mail("Last", "Fourth text."))
    text = _read(outer)
    positions = [text.index(f"{word} text.") for word in ("First", "Second", "Third", "Fourth")]
    assert positions == sorted(positions)
    assert all(text.count(f"{word} text.") == 1 for word in ("First", "Second", "Third", "Fourth"))


@pytest.mark.parametrize("cte", ["", "Content-Transfer-Encoding: base64\n"], ids=["plain", "mislabeled"])
def test_a_long_thread_of_forwarded_messages(cte):
    depth = 300
    opened = "".join(
        f'Subject: Message {n}\nMIME-Version: 1.0\nContent-Type: multipart/mixed; boundary="b{n}"\n\n'
        f"--b{n}\nContent-Type: text/plain\n\nText {n}.\n--b{n}\nContent-Type: message/rfc822\n{cte}\n"
        for n in range(depth)
    )
    closed = "".join(f"\n--b{n}--\n" for n in reversed(range(depth)))
    source = f"From: a@example.com\n{opened}Subject: First notice\n\n{NOTICE}\n{closed}"
    text = ingest(DocumentInput(content=source, format=DocumentFormat.EMAIL))
    assert [line for line in text.splitlines() if line.startswith("Text ")] == [f"Text {n}." for n in range(depth)]
    assert text.rstrip().endswith(f"Subject: First notice\n\n{NOTICE}")


def test_an_encoded_message_part():
    inner = base64.encodebytes(_mail("Notice", NOTICE).as_bytes()).decode()
    source = (
        "From: a@example.com\nTo: b@example.com\nSubject: Fwd\nMIME-Version: 1.0\n"
        'Content-Type: multipart/mixed; boundary="X"\n\n--X\nContent-Type: text/plain\n\nHi.\n'
        f"--X\nContent-Type: message/rfc822\nContent-Transfer-Encoding: base64\n\n{inner}\n--X--\n"
    )
    text = ingest(DocumentInput(content=source, format=DocumentFormat.EMAIL))
    assert text.rstrip().endswith(f"Subject: Notice\n\n{NOTICE}")


def test_other_attachments_stay_out():
    outer = _mail("Files", "Two files.")
    outer.add_attachment(b"%PDF-1.4", maintype="application", subtype="pdf", filename="a.pdf")
    outer.add_attachment("side note", filename="note.txt")
    assert _read(outer).endswith("Subject: Files\n\nTwo files.")


def test_an_outlook_message_with_messages_attached(monkeypatch):
    import olefile

    folder = "__attach_version1.0_#0000000{}/__substg1.0_3701000D/"
    first, second = folder.format(0), folder.format(1)
    streams = {
        "__substg1.0_0037001F": "Fwd", "__substg1.0_1000001F": "See attached.",
        first + "__substg1.0_0037001F": "Notice", first + "__substg1.0_1000001F": NOTICE,
        first + first + "__substg1.0_1000001F": "Innermost.",
        second + "__substg1.0_0037001F": "Reply",
        "__attach_version1.0_#00000002/__substg1.0_3701001F": "not a message",
    }
    monkeypatch.setattr(
        olefile, "OleFileIO", lambda *a, **k: _FakeOle({name: text.encode("utf-16-le") for name, text in streams.items()}),
    )
    text = ingest(DocumentInput(content=base64.b64encode(b"x").decode(), format=DocumentFormat.EMAIL, filename="m.msg"))
    assert text.split() == f"Subject: Fwd See attached. Subject: Notice {NOTICE} Innermost. Subject: Reply".split()


def _thread_of_files(depth: int) -> str:
    message = f"Subject: First notice\n\n{NOTICE}\n"
    for n in reversed(range(depth)):
        message = (
            f'Subject: Message {n}\nContent-Type: multipart/mixed; boundary="b{n}"\n\n'
            f"--b{n}\nContent-Type: text/plain\n\nText {n}.\n"
            f'--b{n}\nContent-Type: application/octet-stream; name="m.eml"\n\n{message}\n--b{n}--\n'
        )
    return message


def test_a_long_thread_of_message_files_keeps_every_word(monkeypatch):
    parsed = []
    parse = email_ingestor._parse
    monkeypatch.setattr(email_ingestor, "_parse", lambda source: parsed.append(len(source)) or parse(source))
    monkeypatch.setattr(email_ingestor, "_PARSE_AGAIN_LEAST", 0)
    source = _thread_of_files(60)
    text = ingest(DocumentInput(content=source, format=DocumentFormat.EMAIL))
    assert [line for line in text.splitlines() if line.startswith("Text ")] == [f"Text {n}." for n in range(60)]
    assert text.count(NOTICE) == 1
    assert sum(parsed) <= 5 * len(source.encode())


def test_a_thread_too_deep_for_the_parser_is_kept_as_text():
    source = f"Subject: First notice\n\n{NOTICE}\n"
    for _ in range(3000):
        source = f"Content-Type: message/rfc822\n\n{source}"
    text = ingest(DocumentInput(content=source, format=DocumentFormat.EMAIL))
    assert text.rstrip().endswith(NOTICE)
