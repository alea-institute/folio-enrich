"""HTML inside a Markdown file reads as its text, not as tags."""

import pytest

from app.models.document import DocumentFormat, DocumentInput
from app.services.ingestion.registry import ingest


def _read(content: str) -> str:
    return ingest(DocumentInput(content=content, format=DocumentFormat.MARKDOWN)).strip()


@pytest.mark.parametrize(
    ("markdown", "text"),
    [
        ("The <b>tenant</b> <u class='x'>shall</u> pay.", "The tenant shall pay."),
        ("Suite 4<br>Boston<BR/>MA", "Suite 4\nBoston\nMA"),
        ("The rent <!-- check this --> is due.", "The rent  is due."),
        ("Notice.\n\n<!-- hidden\nnegligence -->\n\nRent is due.", "Notice.\n\nRent is due."),
        ("<div align='center'>\nLease &amp; Deposit\n</div>\n\nThe *tenant* pays.",
         "Lease & Deposit\n\nThe tenant pays."),
        ("<details>\n<summary>Terms</summary>\n\nThe **tenant** pays.\n\n</details>", "Terms\n\nThe tenant pays."),
        ("<table><tr><td>Rent</td><td>Deposit</td></tr></table>", "Rent\nDeposit"),
        ("<style>\np { color: red }\n</style>\n\nRent.", "Rent."),
    ],
    ids=["inline", "line-break", "comment", "comment-block", "block", "details", "table", "style"],
)
def test_tags_stay_out(markdown, text):
    assert _read(markdown) == text


@pytest.mark.parametrize(
    "text",
    [
        "This lease is between <Name of Party> and <Tenant>.",
        "<Tenant>",
        "Rent is due under <Section>, as <Summary> says. Attach <Source>.",
        "The cost is a <b and c> d.",
        "<Section> of the lease applies.",
        "<head> Head of State signs.",
        "Pay if 1 < 2 and 3 > 2.",
        "Write to a@example.com.",
    ],
    ids=["blanks", "blank-line", "blanks-named-like-tags", "inequality", "blank-starts-line", "no-end-tag",
         "comparison", "address"],
)
def test_text_with_angle_brackets_stays(text):
    assert _read(text) == text


def test_a_blank_inside_an_html_block_stays():
    assert _read("<div>\nBetween <Landlord> and <b>us</b>\n</div>") == "Between <Landlord> and us"


def test_code_stays_as_written():
    assert _read("Use `<b>` here.\n\n```\n<b>x</b>\n```") == "Use <b> here.\n\n<b>x</b>"
