import json

from app.models.annotation import Annotation, Individual, PropertyAnnotation, Span, SPOTriple, TripleLink
from app.models.job import Job, JobResult, JobStatus
from app.services.export.json_exporter import JSONExporter
from app.services.export.jsonl_exporter import JSONLExporter


def test_jsonl_triple_links_match_json():
    folio = "https://folio.openlegalstandard.org/"
    canon = "https://ontology.catholicos.catholic/"
    triples = [
        SPOTriple(
            subject="The court",
            predicate="granted",
            object="the motion",
            sentence="The court granted the motion.",
            subject_links=[
                TripleLink(
                    entity_type="concept", entity_id="court", folio_iri=folio + "RCourt",
                    folio_label="Court", confidence=0.6,
                ),
                TripleLink(entity_type="individual", entity_id="court-mention", confidence=0.9),
            ],
            predicate_links=[
                TripleLink(
                    entity_type="property", entity_id="granted", folio_iri=folio + "RGrants",
                    folio_label="Grants", confidence=0.75,
                ),
            ],
            object_links=[
                TripleLink(
                    entity_type="concept", entity_id="motion", folio_iri=folio + "RMotion",
                    folio_label="Motion", confidence=0.0,
                ),
            ],
            voice="passive",
            normalized=True,
            confidence=0.85,
            source="test",
        ),
        SPOTriple(
            subject="The parish",
            predicate="keeps",
            object="a register",
            sentence="The parish keeps a register.",
            subject_links=[
                TripleLink(
                    entity_type="concept", folio_iri=canon + "parish",
                    folio_label="Parish", confidence=0.8,
                ),
            ],
        ),
        SPOTriple(
            subject="They",
            predicate="met",
            object="again",
            sentence="They met again.",
        ),
    ]
    job = Job(status=JobStatus.COMPLETED, result=JobResult(ontology_id="both", triples=triples))
    json_triples = json.loads(JSONExporter().export(job))["triples"]
    jsonl_rows = [json.loads(line) for line in JSONLExporter().export(job).splitlines()]
    jsonl_triples = [row for row in jsonl_rows if row["record_type"] == "triple"]

    assert [row["has_folio_link"] for row in jsonl_triples] == [True, True, False]
    assert [
        {key: value for key, value in row.items() if key not in {"record_type", "has_folio_link"}}
        for row in jsonl_triples
    ] == json_triples

    for row, triple in zip(jsonl_triples, triples, strict=True):
        for key in ("subject_links", "predicate_links", "object_links"):
            links = getattr(triple, key)
            if links:
                assert row[key] == [link.model_dump() for link in links]
            else:
                assert key not in row


def test_jsonl_mixed_job_keeps_multiline_triple_on_one_line():
    span = Span(start=0, end=5, text="Court")
    triple = SPOTriple(
        subject="Court",
        predicate="grants",
        object="the\nmotion",
        sentence="Court grants\nthe\nmotion.",
    )
    job = Job(
        status=JobStatus.COMPLETED,
        result=JobResult(
            annotations=[Annotation(span=span)],
            individuals=[Individual(name="Court", mention_text="Court", span=span)],
            properties=[PropertyAnnotation(property_text="grants", span=span)],
            triples=[triple],
        ),
    )

    records = [json.loads(line) for line in JSONLExporter().export(job).splitlines()]

    assert [row.get("record_type") for row in records] == [None, "individual", "property", "triple"]
    assert records[-1]["id"] == triple.id
    assert records[-1]["object"] == triple.object
    assert records[-1]["sentence"] == triple.sentence
