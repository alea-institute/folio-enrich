"""An email's attached files are not read, and the reader learns their names."""

import base64
from email.message import EmailMessage

import olefile
import pytest

from app.models.document import DocumentInput
from app.models.job import Job
from app.pipeline.stages.ingestion_stage import IngestionStage
from app.services.ingestion.email_ingestor import EmailIngestor
from tests.test_email_ingestion import _FakeOle


def make_email(subject="Lease", body="Please review.") -> EmailMessage:
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = "ann@example.com", "bo@example.com", subject
    msg.set_content(body)
    return msg


def attach(msg, name, kind="application/pdf", data=b"SECRET", **extra):
    msg.add_attachment(data, *kind.split("/"), **({"filename": name} if name else {}), **extra)


def read(msg, filename="mail.eml", encode=True):
    raw = msg if isinstance(msg, bytes) else msg.as_bytes()
    content = base64.b64encode(raw).decode() if encode else raw.decode()
    text, _, notices = EmailIngestor().ingest_with_notices(DocumentInput(content=content, filename=filename))
    assert "SECRET" not in text and base64.b64encode(b"SECRET").decode() not in text
    return text, notices


@pytest.mark.parametrize("encode", [True, False])
def test_one_attachment(encode):
    msg = make_email()
    attach(msg, "Lease (signed).pdf")
    text, notices = read(msg, encode=encode)
    assert "Please review." in text
    assert notices == ["The attachment “Lease (signed).pdf” was not read. Upload it separately."]


def test_several_attachments():
    msg = make_email()
    attach(msg, "a.pdf")
    attach(msg, "b.docx")
    assert read(msg)[1] == ["2 attachments were not read: “a.pdf” and “b.docx”. Upload them separately."]
    attach(msg, "Übergabe, Anhang.txt", "application/octet-stream")
    assert read(msg)[1] == [
        "3 attachments were not read: “a.pdf”, “b.docx”, and “Übergabe, Anhang.txt”. Upload them separately."]


def test_many_attachments_are_counted():
    msg = make_email()
    for n in range(13):
        attach(msg, f"{n}.pdf")
    [notice] = read(msg)[1]
    assert notice.startswith("13 attachments were not read: “0.pdf”, ")
    assert notice.endswith("“9.pdf”, and 3 more. Upload them separately.")


def test_no_name():
    msg = make_email()
    attach(msg, None)
    assert read(msg)[1] == ["The attachment, which has no name, was not read. Upload it separately."]
    attach(msg, "a.pdf")
    assert read(msg)[1] == ["2 attachments were not read: one with no name and “a.pdf”. Upload them separately."]


def test_a_text_attachment_is_named():
    msg = make_email()
    msg.add_attachment("SECRET", filename="terms.txt")
    assert "“terms.txt”" in read(msg)[1][0]


def test_a_file_in_an_attached_message_is_named_once():
    inner = make_email("Earlier", "See the lease.")
    attach(inner, "inner.pdf")
    msg = make_email()
    msg.add_attachment(inner)
    text, notices = read(msg)
    assert "See the lease." in text
    assert notices == ["The attachment “inner.pdf” was not read. Upload it separately."]


def test_an_attached_message_is_read_so_it_is_not_named():
    msg = make_email()
    attach(msg, "earlier.eml", "application/octet-stream", make_email("Earlier", "See the lease.").as_bytes())
    text, notices = read(msg)
    assert "See the lease." in text and notices == []


def test_an_email_that_is_only_a_file():
    raw = (b"From: a@example.com\nContent-Type: application/pdf; name=scan.pdf\n"
           b"Content-Transfer-Encoding: base64\n\nU0VDUkVU\n")
    assert read(raw)[1] == ["The attachment “scan.pdf” was not read. Upload it separately."]


def test_a_wrong_boundary_still_names_the_file():
    msg = make_email()
    attach(msg, "a.pdf")
    raw = msg.as_bytes()
    mark = raw.split(b'boundary="')[1].split(b'"')[0]
    raw = raw.replace(b'boundary="' + mark, b'boundary="wrong')
    text, notices = read(raw)
    assert "Please review." in text
    assert notices == ["The attachment “a.pdf” was not read. Upload it separately."]


def test_nothing_to_say():
    plain = make_email()
    assert read(plain)[1] == []
    plain.add_alternative("<p>Please review.</p>", subtype="html")
    assert read(plain)[1] == []
    # A logo in the text, and a signature's code.
    plain.get_payload()[1].add_related(b"SECRET", "image", "png", cid="<logo>", filename="image001.png", disposition="inline")
    attach(plain, "smime.p7s", "application/pkcs7-signature")
    assert read(plain)[1] == []
    attach(plain, "photo.png", "image/png", cid="<photo>")
    assert "“photo.png”" in read(plain)[1][0]


def test_a_name_stays_on_one_short_line():
    raw = (b"From: a@example.com\nContent-Type: application/pdf; name*=utf-8''" + b"%0A%E2%80%AEevil%09" + b"x" * 200
           + b".pdf\n\nx\n")
    [notice] = read(raw)[1]
    name = notice.split("“")[1].split("”")[0]
    assert name.isprintable() and name.startswith("evil xxx") and name.endswith("xxx.pdf") and len(name) == 80


def properties(**values):
    return b"\0" * 8 + b"".join(
        int(tag[1:], 16).to_bytes(4, "little") + b"\0" * 4 + value.to_bytes(8, "little") for tag, value in values.items())


def test_outlook_message(monkeypatch):
    def wide(text):
        return text.encode("utf-16-le")

    a = "__attach_version1.0_#0000000{}/"
    embedded = a.format(1) + "__substg1.0_3701000D/"
    streams = {
        "__substg1.0_1000001F": wide("Please review."),
        a.format(0) + "__substg1.0_3707001F": wide("Lease (signed).pdf"),
        a.format(0) + "__substg1.0_3704001F": wide("LEASE~1.PDF"),
        a.format(1) + "__substg1.0_3001001F": wide("Earlier"),
        embedded + "__substg1.0_1000001F": wide("See the lease."),
        embedded + a.format(0) + "__substg1.0_3704001E": b"INNER.PDF",
        a.format(2) + "__substg1.0_3707001F": wide("image001.png"),
        a.format(2) + "__properties_version1.0": properties(t7FFE000B=1),
        a.format(3) + "__substg1.0_3707001F": wide("image002.png"),
        a.format(3) + "__properties_version1.0": properties(t0E200003=9, t37140003=4),
        a.format(4) + "__substg1.0_3707001F": wide("smime.p7s"),
        a.format(4) + "__substg1.0_370E001F": wide("application/pkcs7-signature"),
        a.format(5) + "__properties_version1.0": properties(t7FFE000B=0, t37140003=0),
    }
    monkeypatch.setattr(olefile, "OleFileIO", lambda *_: _FakeOle(streams))
    text, notices = read(b"x", "mail.msg")
    assert "Please review." in text and "See the lease." in text
    assert notices == [
        "3 attachments were not read: “Lease (signed).pdf”, “INNER.PDF”, and one with no name. Upload them separately."]


async def test_the_page_and_the_job_get_the_notice(client):
    msg = make_email()
    attach(msg, "a.pdf")
    body = {"content": msg.as_string(), "filename": "mail.eml"}
    said = "The attachment “a.pdf” was not read. Upload it separately."
    assert (await client.post("/enrich/extract", json=body)).json()["notices"] == [said]
    job = await IngestionStage().execute(Job(input=DocumentInput(content=msg.as_string(), format="email", filename="mail.eml")))
    assert said in str(job.result.metadata["stage_failures"]) + str(job.result.metadata["activity_log"])
