"""A message attached to an email is read, after the email's own text."""

import base64
from email.message import EmailMessage

import pytest

from app.models.document import DocumentFormat, DocumentInput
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


def _count_parses(monkeypatch) -> list[int]:
    from app.services.ingestion import email_ingestor

    sizes = []
    parse = email_ingestor.email.message_from_bytes

    def counted(source, **options):
        sizes.append(len(source))
        return parse(source, **options)

    monkeypatch.setattr(email_ingestor.email, "message_from_bytes", counted)
    return sizes


def test_a_deep_chain_of_messages_is_parsed_once(monkeypatch):
    """Parsing each level again made 20 KB of nested messages take seconds."""
    message = _mail("Level 0", "Text 0.")
    for level in range(1, 30):
        outer = _mail(f"Level {level}", f"Text {level}.")
        outer.add_attachment(message)
        message = outer
    parses = _count_parses(monkeypatch)
    text = _read(message)
    assert all(text.count(f"Text {level}.\n") == 1 for level in range(1, 30))
    assert text.endswith("Text 0.")
    assert len(parses) == 1


def test_files_inside_files_are_read_to_a_limit(monkeypatch):
    message = _mail("File 0", "Text 0.")
    for level in range(1, 15):
        outer = _mail(f"File {level}", f"Text {level}.")
        outer.add_attachment(message.as_bytes(), maintype="application", subtype="octet-stream", filename="a.eml", cte="8bit")
        message = outer
    parses = _count_parses(monkeypatch)
    text = _read(message)
    assert text.count("Text ") == len(parses) == 11
    assert text.endswith("Text 4.")
