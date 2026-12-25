"""The speaker of a reported statement is the head of its subject."""

from uuid import uuid4

import pytest

from app.models.document import CanonicalText, DocumentInput
from app.models.job import Job
from app.services.proposition.extractor import PropositionExtractor


def _extract(text: str):
    job = Job(id=uuid4(), input=DocumentInput(content=text))
    job.result.canonical_text = CanonicalText(full_text=text)
    return PropositionExtractor().extract(job)


@pytest.mark.parametrize(
    "text, role",
    [
        ("The court that heard the plaintiff's motion held that the statute applies.", "court"),
        ("The judge who sentenced the defendant found that the report was reliable.", "court"),
        ("The panel in the appellant's first appeal concluded that the claim was timely.", "court"),
        ("The defendant who sued the plaintiff argues that the notice was late.", "defendant"),
        ("The defendant's expert testified that the brakes failed.", "defendant"),
        ("The plaintiffs contend that the notice was late.", "plaintiff"),
        ("The appellant's brief argues that the judge erred.", "appellant"),
        ("The doctor who treated the plaintiff testified that the injury was severe.", "party"),
        ("The Supreme Court held that the plaintiff must prove causation.", "court"),
    ],
)
def test_reported_statement_belongs_to_its_speaker(text, role) -> None:
    propositions = _extract(text)
    assert [p.asserter.role.value for p in propositions] == [role]
