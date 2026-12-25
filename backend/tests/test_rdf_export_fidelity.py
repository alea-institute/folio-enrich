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
from app.models.job import Job, JobResult
from app.services.export.registry import get_exporter

OA = Namespace("http://www.w3.org/ns/oa#")
FOLIO = Namespace("https://folio.openlegalstandard.org/")


def _graph(**result) -> Graph:
    turtle = get_exporter("rdf").export(Job(result=JobResult(**result)))
    return Graph().parse(data=turtle, format="turtle")


@pytest.mark.parametrize("label, expected", [("Depósito", "Depósito"), (None, "depot")])
def test_unlinked_concept_keeps_its_annotation_body(label, expected):
    graph = _graph(annotations=[Annotation(
        span=Span(start=0, end=5, text="depot"),
        concepts=[ConceptMatch(concept_text="depot", folio_label=label)],
    )])
    [annotation] = graph.subjects(RDF.type, OA.Annotation)
    body = graph.value(annotation, OA.hasBody)
    assert (body, RDF.type, SKOS.Concept) in graph
    assert graph.value(body, SKOS.prefLabel) == Literal(expected)


@pytest.mark.parametrize(
    "iri", ["https://example.org/a b", "https://example.org/<a>", 'https://example.org/"a|b"']
)
def test_malformed_iri_does_not_lose_the_document(iri):
    """rdflib refuses to serialize the whole graph if one IRI holds these characters."""
    span = Span(start=0, end=1, text="x")
    links = [TripleLink(entity_type="concept", folio_iri=iri)]
    graph = _graph(
        annotations=[
            Annotation(span=span, concepts=[ConceptMatch(concept_text="x", folio_iri=iri)]),
            Annotation(span=span, concepts=[ConceptMatch(concept_text="y", folio_iri=FOLIO.R1)]),
        ],
        individuals=[Individual(
            name="x", mention_text="x", span=span, class_links=[IndividualClassLink(folio_iri=iri)],
        )],
        properties=[PropertyAnnotation(
            property_text="x", span=span, folio_iri=iri,
            domain_iris=[iri], range_iris=[iri], inverse_of_iri=iri,
        )],
        triples=[SPOTriple(
            subject="x", predicate="x", object="x", sentence="x",
            subject_links=links, predicate_links=links, object_links=links,
        )],
    )
    bodies = set(graph.objects(None, OA.hasBody))
    assert FOLIO.R1 in bodies
    [escaped] = bodies - {FOLIO.R1}
    assert (escaped, RDF.type, OWL.ObjectProperty) in graph
    assert (escaped, RDFS.domain, escaped) in graph


def test_escaping_leaves_valid_iris_alone():
    iri = "https://example.org/東京/R1?a=%20b#c"
    graph = _graph(annotations=[Annotation(
        span=Span(start=0, end=1, text="x"), concepts=[ConceptMatch(concept_text="x", folio_iri=iri)],
    )])
    assert set(graph.objects(None, OA.hasBody)) == {URIRef(iri)}
