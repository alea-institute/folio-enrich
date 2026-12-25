"""RTF text that is deleted, moved away, or hidden stays out of the document."""

import base64

import pytest

from app.models.document import DocumentFormat, DocumentInput
from app.services.ingestion.registry import ingest


def _read(body: str) -> str:
    rtf = r"{\rtf1\ansi\ansicpg1252{\fonttbl{\f0 Arial;}}" + body + "}"
    text = ingest(DocumentInput(content=rtf, format=DocumentFormat.RTF))
    encoded = base64.b64encode(rtf.encode("cp1252")).decode()
    assert ingest(DocumentInput(content=encoded, format=DocumentFormat.RTF)) == text
    return "\n".join(line.strip() for line in text.splitlines() if line.strip())


@pytest.mark.parametrize(
    ("body", "text"),
    [
        (r"The rent is {\deleted\revauthdel1\revdttmdel99 five }{\revised\revauth1 ten }dollars.",
         "The rent is ten dollars."),
        (r"Pay {\mvf\mvauth1 at once }the rent {\mvt\mvauth1 at once }today.", "Pay the rent at once today."),
        (r"The rent {\v secret }is due.", "The rent is due."),
        (r"The \v secret \v0 rent \deleted old \deleted0 is due.", "The rent is due."),
        (r"{\v secret \plain The rent} is due.", "The rent is due."),
        (r"{\deleted old \plain\f0 words }The rent.", "The rent."),
        (r"{\deleted {\b bold \{x\} }\'93old\'94\u8217 ?\emdash\tab }The rent.", "The rent."),
        (r"{\v a {\v0 The rent} b }is due.", "The rentis due."),
        (r"The rent{\deleted {\footnote \plain A dropped note.}} is due.{\footnote \plain A kept note.}",
         "The rent is due.\nA kept note."),
        (r"One.{\deleted\par }Two.", "One.\nTwo."),
    ],
    ids=["deletion", "move", "hidden", "toggles", "plain-shows", "plain-keeps-deletion", "characters", "nested",
         "note", "paragraph-mark"],
)
def test_removed_text_stays_out(body, text):
    assert _read(body) == text


@pytest.mark.parametrize(
    ("body", "text"),
    [
        (r"The \v0 rent \deleted0 is {\vertalc due}.", "The rent is due."),
        (r"Type \\v or \\deleted here.", r"Type \v or \deleted here."),
        (r"Up {\super 2} \viewkind4 now.", "Up 2 now."),
    ],
    ids=["off", "escaped", "longer-words"],
)
def test_other_text_stays(body, text):
    assert _read(body) == text
