"""JSON and JSONL exports name the tags that their own links point to."""

import json

import pytest

from app.models.annotation import (
    Annotation,
    ConceptMatch,
    Individual,
    IndividualClassLink,
    Span,
)
from app.models.document import DocumentInput
from app.models.job import Job
from app.services.export.registry import get_exporter


def _records(name: str) -> tuple[list[dict], list[dict]]:
    job = Job(input=DocumentInput(content="Ms. Diaz, attorney"))
    job.result.annotations = [Annotation(
        id="tag-1", span=Span(start=10, end=18, text="attorney"),
        concepts=[ConceptMatch(concept_text="attorney", folio_iri="urn:lawyer", folio_label="Lawyer")],
    )]
    job.result.individuals = [Individual(
        id="diaz", name="Ms. Diaz", mention_text="Ms. Diaz", individual_type="named_entity",
        span=Span(start=0, end=8, text="Ms. Diaz"),
        class_links=[IndividualClassLink(annotation_id="tag-1", folio_iri="urn:lawyer", folio_label="Lawyer")],
    )]
    text = get_exporter(name).export(job)
    if name == "json":
        data = json.loads(text)
        return data["annotations"], data["individuals"]
    rows = [json.loads(line) for line in text.splitlines()]
    return (
        [row for row in rows if "record_type" not in row],
        [row for row in rows if row.get("record_type") == "individual"],
    )


@pytest.mark.parametrize("name", ["json", "jsonl"])
def test_class_link_resolves_to_a_tag(name) -> None:
    tags, people = _records(name)
    assert [tag["id"] for tag in tags] == ["tag-1"]
    assert people[0]["class_links"][0]["annotation_id"] == tags[0]["id"]
