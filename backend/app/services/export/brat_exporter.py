from __future__ import annotations

import json
import re

from app.models.annotation import UNION_CONCEPT_FIELDS
from app.models.job import Job
from app.services.export.base import ExporterBase, review_fields
from folio_propositions import Proposition


def _field(value: str) -> str:
    """Keep a value on one standoff line: brat is tab- and newline-delimited."""
    return value.replace("\r\n", " ").replace("\r", " ").replace("\n", " ").replace("\t", " ")


def _type_token(value: str) -> str:
    """Keep a brat entity type in a single whitespace-delimited token."""
    return re.sub(r"\s", "_", value)


class BratExporter(ExporterBase):
    """Export in brat standoff annotation format."""

    @property
    def format_name(self) -> str:
        return "brat"

    @property
    def content_type(self) -> str:
        return "text/plain"

    def export(self, job: Job) -> str:
        lines = []
        notes = []
        t_idx = 1
        a_idx = 1

        for ann in job.result.annotations:
            label = "FOLIO_CONCEPT"
            if ann.concepts and ann.concepts[0].branches:
                label = ann.concepts[0].branches[0]

            # T line: entity annotation
            lines.append(
                f"T{t_idx}\t{_type_token(label)} {ann.span.start} {ann.span.end}\t{_field(ann.span.text)}"
            )

            # A lines: attributes
            for concept in ann.concepts:
                if concept.folio_iri:
                    lines.append(f"A{a_idx}\tFOLIO_IRI T{t_idx} {concept.folio_iri}")
                    a_idx += 1
                if concept.folio_label:
                    lines.append(f"A{a_idx}\tFOLIO_Label T{t_idx} {_field(concept.folio_label)}")
                    a_idx += 1

                if job.result.ontology_id == "both":
                    for key in UNION_CONCEPT_FIELDS:
                        value = getattr(concept, key)
                        if value is not None:
                            lines.append(f"A{a_idx}\t{key} T{t_idx} {json.dumps(value)}")
                            a_idx += 1
            review = review_fields(ann)
            if review:
                text = "; ".join(f"{key}: {_field(value)}" for key, value in review.items())
                # Number 1 is the bridges note.
                notes.append(f"#{len(notes) + 2}\tAnnotatorNotes T{t_idx}\t{text}")
            t_idx += 1

        # Individual annotations
        for ind in job.result.individuals:
            label = ind.individual_type.upper()
            primary = ind.primary_class_link
            if primary and primary.folio_label:
                label = primary.folio_label

            lines.append(
                f"T{t_idx}\t{_type_token(label)} {ind.span.start} {ind.span.end}\t{_field(ind.mention_text)}"
            )

            if ind.name != ind.mention_text:
                lines.append(f"A{a_idx}\tCanonicalName T{t_idx} {_field(ind.name)}")
                a_idx += 1

            for cl in ind.class_links if primary else ():
                if cl.folio_iri:
                    lines.append(f"A{a_idx}\tFOLIO_IRI T{t_idx} {cl.folio_iri}")
                    a_idx += 1

            t_idx += 1

        # Property annotations
        for prop in job.result.properties:
            label = prop.folio_label or "PROPERTY"
            lines.append(
                f"T{t_idx}\t{_type_token(label)} {prop.span.start} {prop.span.end}\t{_field(prop.property_text)}"
            )

            if prop.folio_iri:
                lines.append(f"A{a_idx}\tFOLIO_IRI T{t_idx} {prop.folio_iri}")
                a_idx += 1

            t_idx += 1

        # Triple annotations (as relation lines)
        r_idx = 1
        for t in job.result.triples:
            if t.subject_span and t.object_span:
                # Create entity annotations for subject and object
                lines.append(f"T{t_idx}\tTRIPLE_SUBJECT {t.subject_span.start} {t.subject_span.end}\t{_field(t.subject)}")
                subj_t = t_idx
                t_idx += 1
                lines.append(f"T{t_idx}\tTRIPLE_OBJECT {t.object_span.start} {t.object_span.end}\t{_field(t.object)}")
                obj_t = t_idx
                t_idx += 1
                lines.append(f"R{r_idx}\t{_field(t.predicate).replace(' ', '_')} Arg1:T{subj_t} Arg2:T{obj_t}")
                r_idx += 1

        # Keep the legacy export byte-identical unless propositions actually exist.
        if job.result.propositions:
            proposition_lines = self.export_propositions(
                job.result.propositions, t_start=t_idx, a_start=a_idx
            )
            if proposition_lines:
                lines.extend(proposition_lines.splitlines())

        if job.result.ontology_id == "both":
            lines.append(f"#1\tAnnotatorNotes T1\tbridges {json.dumps(job.result.bridges or [])}")
        return "\n".join(lines + notes)

    @staticmethod
    def export_propositions(
        propositions: list[Proposition], *, t_start: int = 1, a_start: int = 1
    ) -> str:
        lines: list[str] = []
        t_idx, a_idx = t_start, a_start
        for proposition in propositions:
            if proposition.start_char is None or proposition.end_char is None:
                continue
            label = proposition.proposition_type.upper().replace(" ", "_").replace("-", "_")
            text = proposition.text or ""
            lines.append(
                f"T{t_idx}\t{label} {proposition.start_char} {proposition.end_char}\t{_field(text)}"
            )
            if proposition.asserter is not None:
                lines.append(f"A{a_idx}\tAsserter T{t_idx} {proposition.asserter.role.value}")
                a_idx += 1
            if proposition.validator is not None:
                lines.append(f"A{a_idx}\tValidator T{t_idx} {proposition.validator.role.value}")
                a_idx += 1
            lines.append(f"A{a_idx}\tDisposition T{t_idx} {proposition.disposition.value}")
            a_idx += 1
            t_idx += 1
        return "\n".join(lines)
