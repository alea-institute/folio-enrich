from __future__ import annotations

import io
import json

from app.models.annotation import UNION_CONCEPT_FIELDS, TripleLink
from app.models.job import Job
from app.services.export.base import REVIEW_COLUMNS, ExporterBase, review_cells, union_cells
from app.services.export.sanitize import has_formula_prefix, spreadsheet_csv_writer


class Neo4jExporter(ExporterBase):
    @property
    def format_name(self) -> str:
        return "neo4j"

    @property
    def content_type(self) -> str:
        return "text/csv"

    def export(self, job: Job) -> str:
        # Produce two CSVs: nodes and relationships, separated by a marker
        nodes_buf = io.StringIO()
        rels_buf = io.StringIO()

        write_node = spreadsheet_csv_writer(nodes_buf)
        write_relationship_row = spreadsheet_csv_writer(rels_buf)

        def write_relationship(row: list, review: tuple | list = ("",) * len(REVIEW_COLUMNS)) -> None:
            write_relationship_row([*row, *review])

        # Nodes header
        extra = list(UNION_CONCEPT_FIELDS) + ["bridges"] if job.result.ontology_id == "both" else []
        write_node([":ID", "name", "iri", "branch", ":LABEL"] + extra)

        seen_concepts: set[str] = set()
        unlinked_ids: dict[str, str] = {}

        # Document node
        doc_id = f"doc_{job.id}"
        write_node([doc_id, str(job.id), "", "", "Document"] + (["", "", "", "", "", json.dumps(job.result.bridges or [])] if extra else []))

        # Ordinary jobs keep their legacy fallback IDs when those IDs are safe.
        generate_ids = bool(job.review_set) or any(
            not concept.folio_iri and has_formula_prefix(concept.concept_text)
            for ann in job.result.annotations for concept in ann.concepts
        )
        reserved_ids = set()
        if generate_ids:
            reserved_ids = {
                concept.folio_iri
                for ann in job.result.annotations for concept in ann.concepts
                if concept.folio_iri
            }
            reserved_ids.update(
                link.folio_iri for triple in job.result.triples
                for link in (*triple.subject_links, *triple.object_links)
                if link.entity_type == "concept" and link.folio_iri
            )
            reserved_ids.update(
                link.folio_iri for ind in job.result.individuals for link in ind.class_links if link.folio_iri
            )
            reserved_ids.update(
                iri for prop in job.result.properties for iri in (*prop.domain_iris, *prop.range_iris)
            )
        concept_number = 0

        # Relationships header
        write_relationship([":START_ID", ":END_ID", ":TYPE", "confidence", "span_start", "span_end"], REVIEW_COLUMNS)

        for ann in job.result.annotations:
            for concept in ann.concepts:
                node_id = concept.folio_iri or concept.concept_text
                if generate_ids and not concept.folio_iri:
                    if concept.concept_text not in unlinked_ids:
                        concept_number += 1
                        while f"concept_{concept_number}" in reserved_ids:
                            concept_number += 1
                        unlinked_ids[concept.concept_text] = f"concept_{concept_number}"
                    node_id = unlinked_ids[concept.concept_text]
                if node_id not in seen_concepts:
                    seen_concepts.add(node_id)
                    write_node([
                        node_id,
                        concept.folio_label or concept.concept_text,
                        concept.folio_iri or "",
                        concept.branches[0] if concept.branches else "",
                        "Concept",
                    ] + (union_cells(concept) + [""] if extra else []))
                # Relationship
                write_relationship([
                    doc_id, node_id, "CONTAINS_CONCEPT",
                    f"{concept.confidence:.4f}",
                    ann.span.start, ann.span.end,
                ], review_cells(ann))

        labels = {
            link.folio_iri: link.folio_label
            for links in (
                *(ind.class_links for ind in job.result.individuals),
                *(triple.subject_links + triple.object_links for triple in job.result.triples),
            )
            for link in links if link.folio_iri and link.folio_label
        }

        def concept_node(iri: str, branch: str = "") -> str:
            """Return a concept's node ID, writing the node if no tag has.

            Importers reject a relationship whose node is missing.
            """
            if iri not in seen_concepts:
                seen_concepts.add(iri)
                write_node([iri, labels.get(iri, iri), iri, branch, "Concept"] + [""] * len(extra))
            return iri

        # Individual nodes and relationships
        for ind in job.result.individuals:
            ind_id = f"ind_{ind.id}"
            write_node([
                ind_id,
                ind.name,
                "",
                "",
                "Individual",
            ] + [""] * len(extra))
            # Link individual to document
            write_relationship([
                doc_id, ind_id, "CONTAINS_INDIVIDUAL",
                f"{ind.confidence:.4f}",
                ind.span.start, ind.span.end,
            ])
            # Link individual to its class concepts
            for cl in ind.class_links:
                if cl.folio_iri:
                    write_relationship([
                        ind_id, concept_node(cl.folio_iri, cl.branch), "INSTANCE_OF",
                        f"{cl.confidence:.4f}",
                        "", "",
                    ])

        # Property nodes and relationships
        for prop in job.result.properties:
            prop_id = f"prop_{prop.id}"
            write_node([
                prop_id,
                prop.folio_label or prop.property_text,
                prop.folio_iri or "",
                "",
                "Property",
            ] + [""] * len(extra))
            # Link property to document
            write_relationship([
                doc_id, prop_id, "CONTAINS_PROPERTY",
                f"{prop.confidence:.4f}",
                prop.span.start, prop.span.end,
            ])
            # Link property to domain/range concepts
            for domain_iri in prop.domain_iris:
                write_relationship([prop_id, concept_node(domain_iri), "HAS_DOMAIN", "", "", ""])
            for range_iri in prop.range_iris:
                write_relationship([prop_id, concept_node(range_iri), "HAS_RANGE", "", "", ""])

        # Triple relationships (subject → predicate → object)
        individual_ids = {ind.id for ind in job.result.individuals}

        def endpoint(links: list[TripleLink]) -> str | None:
            """Return the node a triple's end refers to, writing it if needed.

            A triple can link to a concept that no annotation carries, so its node
            comes from the link. An individual no longer in the result is skipped.
            """
            for link in links:
                if link.entity_type == "individual" and link.entity_id in individual_ids:
                    return f"ind_{link.entity_id}"
                if link.entity_type == "concept" and link.folio_iri:
                    return concept_node(link.folio_iri)
            return None

        for t in job.result.triples:
            subj_id = endpoint(t.subject_links)
            obj_id = endpoint(t.object_links)
            if subj_id and obj_id:
                rel_type = t.predicate.upper().replace(" ", "_")
                write_relationship([
                    subj_id, obj_id, rel_type,
                    f"{t.confidence:.4f}",
                    "", "",
                ])

        return (
            "# NODES\n" + nodes_buf.getvalue() +
            "\n# RELATIONSHIPS\n" + rels_buf.getvalue()
        )
