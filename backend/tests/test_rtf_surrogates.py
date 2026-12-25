"""Text from an RTF file must be valid Unicode, or no store can save the job."""

import base64

import pytest

from app.models.document import DocumentFormat, DocumentInput
from app.services.ingestion.registry import ingest


@pytest.mark.parametrize("encode", [str, lambda rtf: base64.b64encode(rtf.encode()).decode()],
                         ids=["raw", "base64"])
@pytest.mark.parametrize(
    ("rtf", "expected"),
    [
        (r"{\rtf1\ansi Signed \u-10179?\u-8704? today.}", "Signed 😀 today."),
        (r"{\rtf1\ansi Signed \u-10179? today.}", "Signed \ufffd today."),
        (r"{\rtf1\ansi Signed \u-8704?\u-10179? today.}", "Signed \ufffd\ufffd today."),
        (r"{\rtf1\ansi Caf\'e9 \u937?.}", "Café Ω."),
    ],
)
def test_surrogate_halves_join_or_are_replaced(rtf, expected, encode):
    text = ingest(DocumentInput(content=encode(rtf), format=DocumentFormat.RTF))
    assert text == expected
    assert text.encode("utf-8")
