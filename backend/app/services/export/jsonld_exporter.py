from __future__ import annotations

import json

from app.models.job import Job
from app.services.export.base import ExporterBase, review_fields, union_fields


_TERMS = {"rating": "rating", "note": "note", "removal_reason": "removalReason"}


class JSONLDExporter(ExporterBase):
    @property
    def format_name(self) -> str:
        return "jsonld"

    @property
    def content_type(self) -> str:
        return "application/ld+json"

    def export(self, job: Job) -> str:
        # Ontology-neutral prefix: FOLIO jobs keep the "folio" prefix bound to the
        # FOLIO base IRI (byte-identical output); Canon jobs use "canon" bound to the
        # Canon base IRI. Both the @context entry and every payload key derive from
        # these so no ontology's base IRI leaks into another ontology's export.
        p = "enrich" if job.result.ontology_id == "both" else job.result.ontology_id  # e.g. "folio" | "canon"

        annotations_ld = []
        for ann in job.result.annotations:
            for concept in ann.concepts:
                annotations_ld.append({
                    "@type": "oa:Annotation",
                    "oa:hasTarget": {
                        "@type": "oa:SpecificResource",
                        "oa:hasSelector": {
                            "@type": "oa:TextPositionSelector",
                            "oa:start": ann.span.start,
                            "oa:end": ann.span.end,
                            "oa:exact": ann.span.text,
                        },
                    },
                    "oa:hasBody": {
                        k: v
                        for k, v in {
                            "@type": "skos:Concept",
                            **({f"{p}:{k}": v for k, v in union_fields(concept).items()} if job.result.ontology_id == "both" else {}),
                            "@id": concept.folio_iri or None,
                            "skos:prefLabel": concept.folio_label or concept.concept_text,
                            "skos:definition": concept.folio_definition or "",
                            f"{p}:branch": concept.branches[0] if concept.branches else "",
                            "skos:altLabel": concept.folio_alt_labels or None,
                            "skos:example": concept.folio_examples or None,
                            "rdfs:seeAlso": concept.folio_see_also or None,
                            "dc:source": concept.folio_source or None,
                        }.items()
                        if v is not None
                    },
                    "oa:motivatedBy": "oa:tagging",
                    "schema:confidence": concept.confidence,
                    **{f"{p}:{_TERMS[key]}": value for key, value in review_fields(ann).items()},
                })

        # OWL Named Individuals
        individuals_ld = []
        for ind in job.result.individuals:
            ind_obj = {
                "@type": "owl:NamedIndividual",
                "schema:name": ind.name,
                "oa:hasTarget": {
                    "@type": "oa:SpecificResource",
                    "oa:hasSelector": {
                        "@type": "oa:TextPositionSelector",
                        "oa:start": ind.span.start,
                        "oa:end": ind.span.end,
                        "oa:exact": ind.mention_text,
                    },
                },
                f"{p}:individualType": ind.individual_type,
                "schema:confidence": ind.confidence,
                f"{p}:source": ind.source,
                "rdf:type": [
                    {
                        k: v
                        for k, v in {
                            "@id": cl.folio_iri or "",
                            "skos:prefLabel": cl.folio_label or "",
                            f"{p}:branch": cl.branch,
                        }.items()
                        if v
                    }
                    for cl in ind.class_links
                ],
            }
            if ind.normalized_form:
                ind_obj[f"{p}:normalizedForm"] = ind.normalized_form
            if ind.url:
                ind_obj["schema:url"] = ind.url
            individuals_ld.append(ind_obj)

        # OWL ObjectProperties
        properties_ld = []
        for prop in job.result.properties:
            prop_obj = {
                "@type": "owl:ObjectProperty",
                "oa:hasTarget": {
                    "@type": "oa:SpecificResource",
                    "oa:hasSelector": {
                        "@type": "oa:TextPositionSelector",
                        "oa:start": prop.span.start,
                        "oa:end": prop.span.end,
                        "oa:exact": prop.property_text,
                    },
                },
                "schema:confidence": prop.confidence,
                f"{p}:source": prop.source,
            }
            if prop.folio_iri:
                prop_obj["@id"] = prop.folio_iri
            if prop.folio_label:
                prop_obj["skos:prefLabel"] = prop.folio_label
            if prop.folio_definition:
                prop_obj["skos:definition"] = prop.folio_definition
            if prop.domain_iris:
                prop_obj["rdfs:domain"] = prop.domain_iris
            if prop.range_iris:
                prop_obj["rdfs:range"] = prop.range_iris
            if prop.inverse_of_iri:
                prop_obj["owl:inverseOf"] = {"@id": prop.inverse_of_iri}
            properties_ld.append(prop_obj)

        # SVO Triples
        triples_ld = []
        for t in job.result.triples:
            triple_obj = {
                "@type": "rdf:Statement",
                "rdf:subject": t.subject,
                "rdf:predicate": t.predicate,
                "rdf:object": t.object,
                f"{p}:sentence": t.sentence,
                f"{p}:voice": t.voice,
                "schema:confidence": t.confidence,
            }
            # Link to ontology IRIs if available
            for link in t.subject_links:
                if link.folio_iri:
                    triple_obj[f"{p}:subjectIRI"] = link.folio_iri
                    break
            for link in t.object_links:
                if link.folio_iri:
                    triple_obj[f"{p}:objectIRI"] = link.folio_iri
                    break
            for link in t.predicate_links:
                if link.folio_iri:
                    triple_obj[f"{p}:predicateIRI"] = link.folio_iri
                    break
            triples_ld.append(triple_obj)

        output = {
            "@context": {
                "oa": "http://www.w3.org/ns/oa#",
                "owl": "http://www.w3.org/2002/07/owl#",
                "skos": "http://www.w3.org/2004/02/skos/core#",
                "schema": "http://schema.org/",
                p: job.result.base_iri,
                "rdfs": "http://www.w3.org/2000/01/rdf-schema#",
                "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
                "dc": "http://purl.org/dc/elements/1.1/",
                # A JSON-LD processor discards keys with no IRI, so the four record
                # lists need mappings. They match the RDF export's predicates.
                "annotations": "oa:hasAnnotation",
                "individuals": f"{p}:hasIndividual",
                "properties": f"{p}:hasProperty",
                "triples": f"{p}:hasTriple",
                # Without a type, these values are read as text instead of links.
                **{
                    term: {"@id": term, "@type": "@id"}
                    for term in (
                        "oa:motivatedBy", "rdfs:domain", "rdfs:range",
                        f"{p}:subjectIRI", f"{p}:predicateIRI", f"{p}:objectIRI",
                    )
                },
            },
            "@id": f"urn:folio-enrich:job:{job.id}",
            "@type": "oa:AnnotationCollection",
            "schema:name": f"FOLIO Enrich annotations for job {job.id}",
            "oa:annotatedAt": job.created_at.isoformat(),
            "annotations": annotations_ld,
            "individuals": individuals_ld,
            "properties": properties_ld,
            "triples": triples_ld,
        }
        if job.result.ontology_id == "both":
            output["@context"].update({"folio": job.result.base_iri,
                                       "canon": job.result.peer_base_iri,
                                       "enrich": "urn:folio-enrich:",
                                       "enrich:peer_iri": {"@id": "enrich:peer_iri", "@type": "@id"},
                                       # Bridge records use bare keys.
                                       "enrich:bridges": {
                                           "@id": "enrich:bridges",
                                           "@context": {"@vocab": "urn:folio-enrich:"},
                                       }})
            output["enrich:bridges"] = job.result.bridges or []
        return json.dumps(output, indent=2)
