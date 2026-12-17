from __future__ import annotations

import csv
import json
import io

from app.models.annotation import UNION_CONCEPT_FIELDS
from app.models.job import Job
from app.services.export.base import ExporterBase, union_cells


def _spreadsheet_safe(value):
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + value
    return value


class CSVExporter(ExporterBase):
    @property
    def format_name(self) -> str:
        return "csv"

    @property
    def content_type(self) -> str:
        return "text/csv"

    def export(self, job: Job) -> str:
        output = io.StringIO()
        writer = csv.writer(output)

        def write_row(values):
            writer.writerow(_spreadsheet_safe(value) for value in values)

        # Header
        write_row([
            "span_start", "span_end", "span_text",
            "concept_text", "folio_iri", "folio_label",
            "branch", "branch_color", "confidence", "source",
            "hierarchy_path", "definition",
        ] + ([*UNION_CONCEPT_FIELDS] if job.result.ontology_id == "both" else []))

        # Rows
        for ann in job.result.annotations:
            for concept in ann.concepts:
                hierarchy = " > ".join(concept.hierarchy_path) if concept.hierarchy_path else ""
                write_row([
                    ann.span.start,
                    ann.span.end,
                    ann.span.text,
                    concept.concept_text,
                    concept.folio_iri or "",
                    concept.folio_label or "",
                    concept.branches[0] if concept.branches else "",
                    concept.branch_color or "",
                    f"{concept.confidence:.4f}",
                    concept.source,
                    hierarchy,
                    concept.folio_definition or "",
                ] + (union_cells(concept) if job.result.ontology_id == "both" else []))

        # Individuals section (blank row separator)
        if job.result.individuals:
            write_row([])
            write_row([
                "span_start", "span_end", "mention_text",
                "name", "individual_type", "class_labels",
                "confidence", "source", "normalized_form", "url",
            ])
            for ind in job.result.individuals:
                class_labels = "; ".join(
                    cl.folio_label or "" for cl in ind.class_links
                )
                write_row([
                    ind.span.start,
                    ind.span.end,
                    ind.mention_text,
                    ind.name,
                    ind.individual_type,
                    class_labels,
                    f"{ind.confidence:.4f}",
                    ind.source,
                    ind.normalized_form or "",
                    ind.url or "",
                ])

        # Properties section (blank row separator)
        if job.result.properties:
            write_row([])
            write_row([
                "span_start", "span_end", "property_text",
                "folio_iri", "folio_label", "confidence",
                "source", "match_type", "domain_iris", "range_iris",
            ])
            for prop in job.result.properties:
                write_row([
                    prop.span.start,
                    prop.span.end,
                    prop.property_text,
                    prop.folio_iri or "",
                    prop.folio_label or "",
                    f"{prop.confidence:.4f}",
                    prop.source,
                    prop.match_type or "",
                    "; ".join(prop.domain_iris),
                    "; ".join(prop.range_iris),
                ])

        # Triples section (blank row separator)
        if job.result.triples:
            write_row([])
            write_row([
                "subject", "predicate", "object", "sentence",
                "voice", "has_folio_link", "subject_iri",
                "object_iri", "predicate_iri", "confidence",
            ])
            for t in job.result.triples:
                subj_iri = next((l.folio_iri for l in t.subject_links if l.folio_iri), "")
                obj_iri = next((l.folio_iri for l in t.object_links if l.folio_iri), "")
                pred_iri = next((l.folio_iri for l in t.predicate_links if l.folio_iri), "")
                has_link = bool(t.subject_links or t.object_links or t.predicate_links)
                write_row([
                    t.subject,
                    t.predicate,
                    t.object,
                    t.sentence,
                    t.voice,
                    str(has_link),
                    subj_iri,
                    obj_iri,
                    pred_iri,
                    f"{t.confidence:.4f}",
                ])

        if job.result.ontology_id == "both":
            write_row([])
            write_row(["bridges"])
            write_row([json.dumps(job.result.bridges or [])])
        return output.getvalue()
