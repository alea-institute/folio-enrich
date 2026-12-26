"""A scanned page that carries only a stamp is named, because its own text was never read."""

import base64
import io

import pytest
from pypdf import PdfWriter
from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, FloatObject, NameObject, NumberObject

from app.models.document import DocumentFormat, DocumentInput
from app.services.ingestion.registry import ingest_with_notices

ECF = "Case 1:23-cv-04567-ABC   Document 45-2   Filed 03/14/24   Page 2 of 3"
NYSCEF = ("FILED: NEW YORK COUNTY CLERK 03/14/2024 05:12 PM INDEX NO. 652345/2023 NYSCEF DOC. NO. 45 "
          "RECEIVED NYSCEF: 03/14/2024 3 of 12 CONFIDENTIAL ACME0001234")
PROSE = "The tenant shall pay the rent on the first day of each month without any deduction. " * 4
FULL, HALF_INCH_LOGO = "612 0 0 792 0 0 cm /Im Do", "36 0 0 36 72 720 cm /Im Do"
STRIPS = " ".join(f"q 612 0 0 99 0 {99 * i} cm /Im Do Q" for i in range(8))
SIDEWAYS = "0 792 -612 0 612 0 cm /Im Do"
NOTICE = ("Page 2 of 3 gave only a few words, such as a stamp. "
          "It holds an image and may need text recognition (OCR).")


def _pdf(*pages: tuple[str, str]) -> DocumentInput:
    """Build a PDF from the text and the drawing commands of each page."""
    writer = PdfWriter()
    name = NameObject

    def stream(data: str, **fields):
        item = DecodedStreamObject()
        item.set_data(data.encode())
        item.update({name(f"/{key}"): value for key, value in fields.items()})
        return writer._add_object(item)

    def named(**items):
        return DictionaryObject({name(f"/{key}"): value for key, value in items.items()})

    font = writer._add_object(named(Type=name("/Font"), Subtype=name("/Type1"), BaseFont=name("/Helvetica")))
    image = stream("\x00", Type=name("/XObject"), Subtype=name("/Image"), Width=NumberObject(1),
                   Height=NumberObject(1), ColorSpace=name("/DeviceGray"), BitsPerComponent=NumberObject(8))
    form = stream("612 0 0 792 0 0 cm /Im Do", Type=name("/XObject"), Subtype=name("/Form"),
                  Resources=named(XObject=named(Im=image)))
    form.get_object()["/Resources"]["/XObject"][name("/Self")] = form
    form.get_object().set_data(b"/Self Do 612 0 0 792 0 0 cm /Im Do")
    small = stream("/Fm Do", Type=name("/XObject"), Subtype=name("/Form"), Resources=named(XObject=named(Fm=form)))
    small.get_object()[name("/Matrix")] = ArrayObject(FloatObject(v) for v in (0.1, 0, 0, 0.1, 0, 0))
    for text, drawing in pages:
        page = writer.add_blank_page(width=612, height=792)
        page[name("/Resources")] = named(Font=named(F1=font), XObject=named(Im=image, Fm=form, Small=small))
        mode = "3 Tr " if drawing.endswith("%read") else ""
        page[name("/Contents")] = stream(f"q {drawing.removesuffix('%read')} Q BT {mode}/F1 9 Tf 20 770 Td ({text}) Tj ET")
    out = io.BytesIO()
    writer.write(out)
    return DocumentInput(content=base64.b64encode(out.getvalue()).decode(), format=DocumentFormat.PDF)


def _notices(text: str, drawing: str) -> list[str]:
    return ingest_with_notices(_pdf((PROSE, ""), (text, drawing), (PROSE, "")))[2]


@pytest.mark.parametrize("stamp", [ECF, NYSCEF, "EXHIBIT A"])
@pytest.mark.parametrize("drawing", [FULL, STRIPS, SIDEWAYS, "/Fm Do"], ids=["one", "strips", "sideways", "form"])
def test_a_stamped_scan_is_named(stamp, drawing):
    assert _notices(stamp, drawing) == [NOTICE]


@pytest.mark.parametrize(("text", "drawing"), [
    ("IN WITNESS WHEREOF, the parties signed this lease.", HALF_INCH_LOGO),
    ("Signature page follows.", ""),
    (PROSE, FULL),
    ("EXHIBIT A", FULL + "%read"),
    ("EXHIBIT A", "/Small Do"),
], ids=["logo", "no-image", "letterhead", "already-read", "scaled-down"])
def test_a_page_that_was_read_gives_no_notice(text, drawing):
    assert _notices(text, drawing) == []


def test_empty_and_stamped_pages_get_their_own_sentence():
    _, _, notices = ingest_with_notices(_pdf((ECF, FULL), ("", FULL), (ECF, FULL), (PROSE, "")))
    assert notices == [
        "Page 2 of 4 gave no text. It holds an image and may need text recognition (OCR).",
        "Pages 1 and 3 of 4 gave only a few words, such as a stamp. "
        "They hold images and may need text recognition (OCR).",
    ]


def test_a_stamp_stays_in_the_text():
    text, _, _ = ingest_with_notices(_pdf((PROSE, ""), ("EXHIBIT A", FULL)))
    assert text.endswith("EXHIBIT A")


def test_a_picture_written_into_the_page_or_a_form_is_named():
    inline = "q 612 0 0 792 0 0 cm BI /W 1 /H 1 /CS /G /BPC 8 ID \x00 EI Q"
    assert _notices(ECF, inline) == [NOTICE]


def test_a_drawing_without_a_picture_is_not_read_again(monkeypatch):
    from pypdf import PdfReader

    from app.services.ingestion import pdf_ingestor

    data = base64.b64decode(_pdf((ECF, "0 0 m 9 9 l S")).content)
    page = PdfReader(io.BytesIO(data)).pages[0]
    del page["/Resources"]["/XObject"]
    monkeypatch.setattr("pypdf.generic.ContentStream", lambda *args: pytest.fail("The drawing was read."))
    assert not pdf_ingestor._is_stamped_scan(page)
