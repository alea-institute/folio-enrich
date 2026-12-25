from __future__ import annotations

import re

from app.models.annotation import UNION_CONCEPT_FIELDS
from app.models.job import Job
from app.services.export.base import ExporterBase, review_fields

# Characters that Turtle forbids inside <...>.
_NOT_IN_IRI = re.compile(r'[\x00-\x20<>"{}|\\^`]')


def _iri(value: str) -> str:
    """Percent-encode forbidden characters: rdflib rejects the whole graph for one."""
    return _NOT_IN_IRI.sub(lambda match: f"%{ord(match[0]):02X}", value)


class RDFExporter(ExporterBase):
    @property
    def format_name(self) -> str:
        return "rdf"

    @property
    def content_type(self) -> str:
        return "text/turtle"

    def export(self, job: Job) -> str:
        from rdflib import BNode, Graph, Literal, Namespace, URIRef
        from rdflib.namespace import DCTERMS, OWL, RDF, RDFS, SKOS, XSD

        g = Graph()

        def add_value(subject, key, value, as_iri=False):
            for v in value if isinstance(value, list) else [value]:
                g.add((subject, NS[key], URIRef(_iri(v)) if as_iri else Literal(v)))

        # Derive the ontology namespace + prefix from the job result so exports are
        # ontology-neutral (FOLIO for FOLIO jobs, Canon for Canon jobs, etc.) rather
        # than hardcoding the FOLIO base IRI. The urn:folio-enrich: URN below is the
        # app name (not the ontology) and stays as-is.
        NS = Namespace("urn:folio-enrich:" if job.result.ontology_id == "both" else job.result.base_iri)
        OA = Namespace("http://www.w3.org/ns/oa#")
        if job.result.ontology_id == "both":
            g.bind("folio", Namespace(job.result.base_iri))
            g.bind("canon", Namespace(job.result.peer_base_iri))
            g.bind("enrich", NS)
        else:
            g.bind(job.result.ontology_id, NS)
        g.bind("oa", OA)
        g.bind("skos", SKOS)

        doc_uri = URIRef(f"urn:folio-enrich:job:{job.id}")
        g.add((doc_uri, RDF.type, OA.AnnotationCollection))

        for i, ann in enumerate(job.result.annotations):
            ann_uri = URIRef(f"urn:folio-enrich:job:{job.id}:ann:{i}")
            g.add((ann_uri, RDF.type, OA.Annotation))
            g.add((doc_uri, OA.hasAnnotation, ann_uri))

            for key, value in review_fields(ann).items():
                g.add((ann_uri, NS["removalReason" if key == "removal_reason" else key], Literal(value)))

            # Target
            target = BNode()
            g.add((ann_uri, OA.hasTarget, target))
            g.add((target, OA.start, Literal(ann.span.start, datatype=XSD.integer)))
            g.add((target, OA.end, Literal(ann.span.end, datatype=XSD.integer)))
            g.add((target, OA.exact, Literal(ann.span.text)))

            # Body (concepts)
            for concept in ann.concepts:
                if concept.folio_iri:
                    concept_uri = URIRef(_iri(concept.folio_iri))
                    g.add((ann_uri, OA.hasBody, concept_uri))
                    g.add((concept_uri, RDF.type, SKOS.Concept))
                    if job.result.ontology_id == "both":
                        for key in UNION_CONCEPT_FIELDS:
                            value = getattr(concept, key)
                            if value is not None:
                                add_value(concept_uri, key, value, as_iri=key == "peer_iri")
                    if concept.folio_label:
                        g.add((concept_uri, SKOS.prefLabel, Literal(concept.folio_label)))
                else:
                    # Without an IRI, a label is all that says what was tagged.
                    unlinked = BNode()
                    g.add((ann_uri, OA.hasBody, unlinked))
                    g.add((unlinked, RDF.type, SKOS.Concept))
                    g.add((unlinked, SKOS.prefLabel, Literal(concept.folio_label or concept.concept_text)))

        # OWL Named Individuals
        for i, ind in enumerate(job.result.individuals):
            ind_uri = URIRef(f"urn:folio-enrich:job:{job.id}:ind:{i}")
            g.add((ind_uri, RDF.type, OWL.NamedIndividual))
            g.add((doc_uri, NS.hasIndividual, ind_uri))
            g.add((ind_uri, RDFS.label, Literal(ind.name)))

            # Target span
            ind_target = BNode()
            g.add((ind_uri, OA.hasTarget, ind_target))
            g.add((ind_target, OA.start, Literal(ind.span.start, datatype=XSD.integer)))
            g.add((ind_target, OA.end, Literal(ind.span.end, datatype=XSD.integer)))
            g.add((ind_target, OA.exact, Literal(ind.mention_text)))

            # Class links (rdf:type)
            for cl in ind.class_links:
                if cl.folio_iri:
                    g.add((ind_uri, RDF.type, URIRef(_iri(cl.folio_iri))))

        # OWL ObjectProperties
        for i, prop in enumerate(job.result.properties):
            prop_uri = URIRef(_iri(prop.folio_iri)) if prop.folio_iri else URIRef(f"urn:folio-enrich:job:{job.id}:prop:{i}")
            g.add((prop_uri, RDF.type, OWL.ObjectProperty))
            g.add((doc_uri, NS.hasProperty, prop_uri))
            if prop.folio_label:
                g.add((prop_uri, RDFS.label, Literal(prop.folio_label)))

            # Target span
            prop_target = BNode()
            g.add((prop_uri, OA.hasTarget, prop_target))
            g.add((prop_target, OA.start, Literal(prop.span.start, datatype=XSD.integer)))
            g.add((prop_target, OA.end, Literal(prop.span.end, datatype=XSD.integer)))
            g.add((prop_target, OA.exact, Literal(prop.property_text)))

            # Domain and range
            for d_iri in prop.domain_iris:
                g.add((prop_uri, RDFS.domain, URIRef(_iri(d_iri))))
            for r_iri in prop.range_iris:
                g.add((prop_uri, RDFS.range, URIRef(_iri(r_iri))))
            if prop.inverse_of_iri:
                g.add((prop_uri, OWL.inverseOf, URIRef(_iri(prop.inverse_of_iri))))

        # SVO Triples as reified RDF statements
        for i, t in enumerate(job.result.triples):
            stmt_uri = URIRef(f"urn:folio-enrich:job:{job.id}:triple:{i}")
            g.add((stmt_uri, RDF.type, RDF.Statement))
            g.add((doc_uri, NS.hasTriple, stmt_uri))
            g.add((stmt_uri, RDF.subject, Literal(t.subject)))
            g.add((stmt_uri, RDF.predicate, Literal(t.predicate)))
            g.add((stmt_uri, RDF.object, Literal(t.object)))
            g.add((stmt_uri, NS.voice, Literal(t.voice)))
            # Link to FOLIO IRIs where available
            for link in t.subject_links:
                if link.folio_iri:
                    g.add((stmt_uri, NS.subjectRef, URIRef(_iri(link.folio_iri))))
            for link in t.object_links:
                if link.folio_iri:
                    g.add((stmt_uri, NS.objectRef, URIRef(_iri(link.folio_iri))))
            for link in t.predicate_links:
                if link.folio_iri:
                    g.add((stmt_uri, NS.predicateRef, URIRef(_iri(link.folio_iri))))

        if job.result.ontology_id == "both":
            for bridge in job.result.bridges or []:
                node = BNode()
                g.add((doc_uri, NS.bridges, node))
                for key, value in bridge.items():
                    add_value(node, key, value)
        return g.serialize(format="turtle")
