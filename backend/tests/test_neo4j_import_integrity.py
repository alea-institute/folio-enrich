"""neo4j-admin import refuses a file whose relationships name a missing node,
and one whose node IDs repeat."""
from __future__ import annotations

import csv
import io

from app.models.annotation import (
    Annotation,
    ConceptMatch,
    Individual,
    PropertyAnnotation,
    Span,
    SPOTriple,
    TripleLink,
)
from app.models.job import Job, JobResult, JobStatus
from app.services.export.registry import get_exporter

FOLIO = "https://folio.openlegalstandard.org/"


def _tables(job: Job) -> tuple[list[dict], list[dict]]:
    nodes, relationships = get_exporter("neo4j").export(job).split("\n# RELATIONSHIPS\n")
    return (
        list(csv.DictReader(io.StringIO(nodes.removeprefix("# NODES\n")))),
        list(csv.DictReader(io.StringIO(relationships))),
    )


def _assert_importable(nodes: list[dict], relationships: list[dict]) -> None:
    ids = [node[":ID"] for node in nodes]
    assert len(ids) == len(set(ids)), "node IDs repeat"
    ends = {row[side] for row in relationships for side in (":START_ID", ":END_ID")}
    assert ends <= set(ids), f"relationships name missing nodes: {ends - set(ids)}"


def _individual(id_: str, name: str, start: int) -> Individual:
    span = Span(start=start, end=start + len(name), text=name)
    return Individual(id=id_, name=name, mention_text=name, span=span)


def _triple(subject: TripleLink, object_: TripleLink) -> SPOTriple:
    return SPOTriple(
        subject="s", predicate="sued", object="o", sentence="s sued o.",
        subject_links=[subject], object_links=[object_],
    )


def _job(**result) -> Job:
    return Job(status=JobStatus.COMPLETED, result=JobResult(**result))


def _concept(iri: str, label: str) -> TripleLink:
    return TripleLink(entity_type="concept", folio_iri=FOLIO + iri, folio_label=label)


def test_triple_link_to_an_unannotated_concept_brings_its_node():
    job = _job(
        annotations=[Annotation(
            span=Span(start=0, end=5, text="court"),
            concepts=[ConceptMatch(concept_text="court", folio_iri=FOLIO + "R1", folio_label="Court")],
        )],
        triples=[
            _triple(_concept("R1", "Court"), _concept("R2", "Mandado de segurança")),
            _triple(_concept("R2", "Mandado de segurança"), _concept("R1", "Court")),
        ],
    )
    nodes, relationships = _tables(job)
    _assert_importable(nodes, relationships)
    added = [node for node in nodes if node[":ID"] == FOLIO + "R2"]
    assert [(n["name"], n["iri"], n[":LABEL"]) for n in added] == [
        ("Mandado de segurança", FOLIO + "R2", "Concept")
    ]
    assert sum(row[":TYPE"] == "SUED" for row in relationships) == 2


def test_added_nodes_fill_every_union_column():
    job = _job(
        ontology_id="both", ontology_name="FOLIO + Canon",
        peer_base_iri="https://ontology.catholicos.catholic/", bridges=[],
        triples=[_triple(_concept("R1", "Court"), _concept("R2", "Writ"))],
    )
    nodes, relationships = _tables(job)
    _assert_importable(nodes, relationships)
    assert all(None not in node and None not in node.values() for node in nodes)


def test_triple_link_to_a_missing_individual_falls_back_to_its_next_link():
    gone = TripleLink(entity_type="individual", entity_id="gone")
    job = _job(
        individuals=[_individual("kept", "Acme", 0)],
        triples=[
            _triple(gone, TripleLink(entity_type="individual", entity_id="kept")),
            SPOTriple(
                subject="s", predicate="paid", object="o", sentence="s paid o.",
                subject_links=[gone, _concept("R1", "Court")],
                object_links=[TripleLink(entity_type="individual", entity_id="kept")],
            ),
        ],
    )
    nodes, relationships = _tables(job)
    _assert_importable(nodes, relationships)
    types = [row[":TYPE"] for row in relationships]
    assert "SUED" not in types
    assert "PAID" in types


def test_ids_that_share_eight_characters_stay_distinct():
    # Review sets supply their own tag IDs, so these need not be random UUIDs.
    span = Span(start=20, end=24, text="sued")
    job = _job(
        individuals=[_individual("individual-1", "Acme", 0), _individual("individual-2", "Zenith", 8)],
        properties=[
            PropertyAnnotation(id="property-1", property_text="sued", span=span),
            PropertyAnnotation(id="property-2", property_text="sued", span=span),
        ],
        triples=[_triple(
            TripleLink(entity_type="individual", entity_id="individual-1"),
            TripleLink(entity_type="individual", entity_id="individual-2"),
        )],
    )
    nodes, relationships = _tables(job)
    _assert_importable(nodes, relationships)
    names = {node[":ID"]: node["name"] for node in nodes}
    [sued] = [row for row in relationships if row[":TYPE"] == "SUED"]
    assert (names[sued[":START_ID"]], names[sued[":END_ID"]]) == ("Acme", "Zenith")
