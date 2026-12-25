"""The Neo4j export keeps every individual's class and every property's domain and range."""

import csv
import io

from app.models.annotation import (
    Annotation, ConceptMatch, Individual, IndividualClassLink, PropertyAnnotation, Span, SPOTriple,
    TripleLink,
)
from app.services.export.neo4j_exporter import Neo4jExporter
from tests.test_sweep_u7_exports import make_job

SPAN = Span(start=0, end=5, text="Smith")


def _read(job) -> tuple[dict[str, list[str]], set[tuple[str, str, str]]]:
    nodes, relationships = Neo4jExporter().export(job).split("\n# RELATIONSHIPS\n")
    rows = list(csv.reader(io.StringIO(nodes.removeprefix("# NODES\n"))))[1:]
    assert len({row[0] for row in rows}) == len(rows), "a node is written twice"
    links = {tuple(row[:3]) for row in list(csv.reader(io.StringIO(relationships)))[1:]}
    ids = {row[0] for row in rows}
    assert all(start in ids and end in ids for start, end, _ in links), "a relationship has no node"
    return {row[0]: row for row in rows}, links


def _person(*links: IndividualClassLink) -> Individual:
    return Individual(id="i1", name="Smith", mention_text="Smith", individual_type="named_entity", span=SPAN,
                      class_links=list(links))


def test_a_class_that_no_tag_carries():
    link = IndividualClassLink(folio_iri="https://x/Person", folio_label="Person", branch="Actor / Player")
    nodes, links = _read(make_job(text="Smith sued.", individuals=[_person(link)]))
    assert ("ind_i1", "https://x/Person", "INSTANCE_OF") in links
    assert nodes["https://x/Person"] == ["https://x/Person", "Person", "https://x/Person", "Actor / Player", "Concept"]


def test_a_class_that_a_tag_carries_keeps_one_node():
    tag = Annotation(span=SPAN, concepts=[ConceptMatch(
        concept_text="person", folio_iri="https://x/Person", folio_label="Person", branches=["Actor"], confidence=0.9)])
    nodes, links = _read(make_job(
        text="Smith sued.", annotations=[tag], individuals=[_person(IndividualClassLink(folio_iri="https://x/Person"))]))
    assert ("ind_i1", "https://x/Person", "INSTANCE_OF") in links
    assert nodes["https://x/Person"][3] == "Actor"


def test_a_class_with_no_iri_adds_nothing():
    _, links = _read(make_job(text="Smith sued.", individuals=[_person(IndividualClassLink(folio_label="Person"))]))
    assert {kind for _, _, kind in links} == {"CONTAINS_INDIVIDUAL"}


def test_domain_and_range():
    prop = PropertyAnnotation(id="p1", property_text="sued", folio_label="sued", span=SPAN,
                              domain_iris=["https://x/Party"], range_iris=["https://x/Party", "https://x/Court"])
    job = make_job(text="Smith sued.", properties=[prop])
    job.result.triples = [SPOTriple(subject="Smith", predicate="sued", object="Jones", sentence="Smith sued.", object_links=[
        TripleLink(entity_type="concept", folio_iri="https://x/Party", folio_label="Party")])]
    nodes, links = _read(job)
    assert {("prop_p1", "https://x/Party", "HAS_DOMAIN"), ("prop_p1", "https://x/Party", "HAS_RANGE"),
            ("prop_p1", "https://x/Court", "HAS_RANGE")} <= links
    assert nodes["https://x/Party"][1] == "Party"
    assert nodes["https://x/Court"][1] == "https://x/Court"
