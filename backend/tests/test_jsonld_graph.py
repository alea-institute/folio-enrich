"""The JSON-LD export must carry its content when a JSON-LD processor reads it.

A processor drops every key that the @context does not map to an IRI, so a test
that reads the file as plain JSON cannot see lost content.
"""
from __future__ import annotations

import pytest
from rdflib import Graph, Literal, Namespace, URIRef
from rdflib.namespace import OWL, RDF, RDFS, SKOS

from app.models.annotation import (
    Annotation,
    ConceptMatch,
    Individual,
    IndividualClassLink,
    PropertyAnnotation,
    Span,
    SPOTriple,
    TripleLink,
)
from app.models.job import Job, JobResult, JobStatus
from app.services.export.registry import get_exporter

OA = Namespace("http://www.w3.org/ns/oa#")
SCHEMA = Namespace("http://schema.org/")
FOLIO = Namespace("https://folio.openlegalstandard.org/")
CANON = Namespace("https://ontology.catholicos.catholic/")
ENRICH = Namespace("urn:folio-enrich:")


def _job(**result) -> Job:
    base = Namespace(result.get("base_iri", str(FOLIO)))
    return Job(
        status=JobStatus.COMPLETED,
        result=JobResult(
            annotations=[
                Annotation(
                    span=Span(start=4, end=11, text="licença"),
                    concepts=[
                        ConceptMatch(
                            concept_text="licença",
                            folio_iri=base["R1"],
                            folio_label="Licença 許可",
                            confidence=0.9,
                            region="shared" if result.get("ontology_id") == "both" else None,
                            peer_iri=CANON["R7"] if result.get("ontology_id") == "both" else None,
                        )
                    ],
                )
            ],
            individuals=[
                Individual(
                    name="Müller",
                    mention_text="Müller",
                    span=Span(start=20, end=26, text="Müller"),
                    class_links=[IndividualClassLink(folio_iri=base["R2"], folio_label="Person")],
                )
            ],
            properties=[
                PropertyAnnotation(
                    property_text="granted",
                    folio_iri=base["P1"],
                    span=Span(start=12, end=19, text="granted"),
                    domain_iris=[base["R3"]],
                    range_iris=[base["R4"]],
                )
            ],
            triples=[
                SPOTriple(
                    subject="Müller",
                    predicate="granted",
                    object="licença",
                    sentence="Müller granted licença.",
                    subject_links=[TripleLink(entity_type="concept", folio_iri=base["R2"])],
                    predicate_links=[TripleLink(entity_type="property", folio_iri=base["P1"])],
                    object_links=[TripleLink(entity_type="concept", folio_iri=base["R1"])],
                )
            ],
            **result,
        ),
    )


def _graph(job: Job) -> Graph:
    return Graph().parse(data=get_exporter("jsonld").export(job), format="json-ld")


@pytest.mark.parametrize(
    "result, ns, vocabulary",
    [
        ({}, FOLIO, FOLIO),
        ({"ontology_id": "canon", "ontology_name": "Canon", "base_iri": str(CANON)}, CANON, CANON),
        ({"ontology_id": "both", "peer_base_iri": str(CANON)}, FOLIO, ENRICH),
    ],
    ids=["folio", "canon", "both"],
)
def test_graph_holds_every_record_with_its_links(result, ns, vocabulary):
    job = _job(**result)
    graph = _graph(job)
    collection = URIRef(f"urn:folio-enrich:job:{job.id}")
    assert (collection, RDF.type, OA.AnnotationCollection) in graph

    annotation = graph.value(collection, OA.hasAnnotation)
    assert graph.value(annotation, OA.hasBody) == ns.R1
    assert graph.value(annotation, OA.motivatedBy) == OA.tagging
    assert (ns.R1, SKOS.prefLabel, Literal("Licença 許可")) in graph
    selector = graph.value(graph.value(annotation, OA.hasTarget), OA.hasSelector)
    assert [graph.value(selector, OA[k]).toPython() for k in ("start", "end", "exact")] == [
        4, 11, "licença",
    ]

    individual = graph.value(collection, vocabulary.hasIndividual)
    assert (individual, RDF.type, OWL.NamedIndividual) in graph
    assert (individual, RDF.type, ns.R2) in graph
    assert (individual, SCHEMA.name, Literal("Müller")) in graph

    assert graph.value(collection, vocabulary.hasProperty) == ns.P1
    assert (ns.P1, RDFS.domain, ns.R3) in graph
    assert (ns.P1, RDFS.range, ns.R4) in graph

    statement = graph.value(collection, vocabulary.hasTriple)
    assert graph.value(statement, RDF.subject) == Literal("Müller")
    assert graph.value(statement, vocabulary.subjectIRI) == ns.R2
    assert graph.value(statement, vocabulary.predicateIRI) == ns.P1
    assert graph.value(statement, vocabulary.objectIRI) == ns.R1


def test_union_graph_holds_peers_and_bridges():
    job = _job(
        ontology_id="both",
        peer_base_iri=str(CANON),
        bridges=[{"folio_iri": str(FOLIO.R1), "matched_on": ["label"], "score": 0.5}],
    )
    graph = _graph(job)
    assert (FOLIO.R1, ENRICH.peer_iri, CANON.R7) in graph
    bridge = graph.value(URIRef(f"urn:folio-enrich:job:{job.id}"), ENRICH.bridges)
    assert graph.value(bridge, ENRICH.folio_iri) == Literal(str(FOLIO.R1))
    assert graph.value(bridge, ENRICH.matched_on) == Literal("label")


def test_empty_job_is_a_valid_empty_collection():
    job = Job(status=JobStatus.COMPLETED)
    graph = _graph(job)
    assert (URIRef(f"urn:folio-enrich:job:{job.id}"), RDF.type, OA.AnnotationCollection) in graph
    assert not list(graph.triples((None, OA.hasAnnotation, None)))
