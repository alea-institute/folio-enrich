"""An email keeps its accents when it names the wrong encoding, in its body and in its headers."""

import base64
import quopri

import pytest

from app.models.document import DocumentFormat, DocumentInput
from app.services.ingestion.registry import ingest

BODY = "The tenant’s café lease costs £5."


def _read(source: bytes) -> tuple[str, str]:
    content = base64.b64encode(source).decode()
    head, body = ingest(DocumentInput(content=content, format=DocumentFormat.EMAIL)).split("\n\n", 1)
    return head, body.strip()


def _with_body(label: str, encoding: str, raw: bytes) -> bytes:
    if encoding == "quoted-printable":
        raw = quopri.encodestring(raw)
    elif encoding == "base64":
        raw = base64.b64encode(raw)
    return (f"From: a@example.com\nMIME-Version: 1.0\nContent-Type: text/plain; charset={label}\n"
            f"Content-Transfer-Encoding: {encoding}\n\n").encode() + raw + b"\n"


@pytest.mark.parametrize("encoding", ["8bit", "quoted-printable", "base64"])
@pytest.mark.parametrize(("label", "real"), [
    ("iso-8859-1", "utf-8"), ("windows-1252", "utf-8"), ("iso-8859-15", "utf-8"), ("gb2312", "utf-8"),
    ("utf-8", "windows-1252"), ("iso-8859-1", "windows-1252"),
])
def test_the_accents_overrule_the_label(label, real, encoding):
    assert _read(_with_body(label, encoding, BODY.encode(real)))[1] == BODY


@pytest.mark.parametrize(("label", "text"), [
    ("iso-8859-1", "café à la carte, señor"), ("windows-1252", "“Café” – £5"), ("koi8-r", "Договор аренды"),
    ("windows-1251", "Договор аренды"), ("gb2312", "租赁合同"), ("gb2312", "联通"), ("big5", "租賃合約"),
    ("shift_jis", "賃貸借契約"), ("iso-2022-jp", "賃貸借契約"), ("euc-kr", "임대차 계약"), ("utf-8", "Договор 租赁合同"),
])
def test_a_right_label_still_counts(label, text):
    assert _read(_with_body(label, "base64", text.encode(label)))[1] == text


def test_a_chinese_name_outside_the_labeled_set():
    assert _read(_with_body("gb2312", "8bit", "朱镕基".encode("gbk")))[1] == "朱镕基"


def test_one_damaged_byte_costs_only_itself():
    assert _read(_with_body("utf-8", "8bit", "Café résumé ".encode() + b"\xff" + b" end"))[1] == "Café résumé \ufffd end"


def _encoded(charset: str, raw: bytes) -> bytes:
    return b"=?" + charset.encode() + b"?B?" + base64.b64encode(raw) + b"?="


@pytest.mark.parametrize("name", [
    "Café’s".encode(), "Café’s".encode("windows-1252"),
    _encoded("iso-8859-1", "Café’s".encode()), _encoded("utf-8", "Café’s".encode("windows-1252")),
    _encoded("iso-8859-1", "Café’s".encode("windows-1252")),
    _encoded("iso-8859-1", "Café’s".encode()[:4]) + b"\n " + _encoded("iso-8859-1", "Café’s".encode()[4:]),
    b"=?iso-8859-1?Q?Caf=C3=A9=E2=80=99s?=",
    _encoded("utf-8", "Café’s".encode()),
], ids=["raw-utf8", "raw-1252", "labeled-latin1", "labeled-utf8", "curly-latin1", "split", "q", "right"])
def test_headers_keep_their_accents(name):
    head, _ = _read(b"From: " + name + b" <a@example.com>\nSubject: Re: " + name + b"\n rent\n\nBody\n")
    assert head == "From: Café’s <a@example.com>\nSubject: Re: Café’s rent"


def test_a_comma_in_a_mislabeled_name_does_not_split_the_address():
    head, _ = _read(b"From: " + _encoded("iso-8859-1", "Café, Inc.".encode()) + b" <a@example.com>\n\nBody\n")
    assert head == 'From: "Café, Inc." <a@example.com>'
