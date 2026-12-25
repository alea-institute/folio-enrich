from __future__ import annotations

import abc
import json

from app.models.annotation import Annotation, SPOTriple, UNION_CONCEPT_FIELDS
from app.models.job import Job


def union_fields(concept) -> dict:
    return {k: v for k, v in concept.model_dump().items() if k in UNION_CONCEPT_FIELDS}


def union_cells(concept) -> list:
    cells = []
    for key in UNION_CONCEPT_FIELDS:
        value = getattr(concept, key)
        cells.append(json.dumps(value) if isinstance(value, list) else value)
    return cells


# The last columns of each table that lists tags.
REVIEW_COLUMNS = ("rating", "note", "removal_reason")


def review_fields(ann: Annotation) -> dict[str, str]:
    """A tag's rating and note, and why it was removed. Only what a reviewer gave.

    In a review set each candidate has its own feedback, so take the first concept's.
    """
    primary = ann.concepts[0].candidate_id if ann.concepts else None
    for item in ann.feedback:
        if item.review_primary is None or item.review_primary.candidate_id == primary:
            values = (item.rating, item.comment, item.removal_reason)
            return {key: value for key, value in zip(REVIEW_COLUMNS, values, strict=True) if value}
    return {}


def review_cells(ann: Annotation) -> list[str]:
    fields = review_fields(ann)
    return [fields.get(key, "") for key in REVIEW_COLUMNS]


def triple_link_fields(triple: SPOTriple) -> dict[str, list[dict]]:
    link_sets = {
        "subject_links": triple.subject_links,
        "predicate_links": triple.predicate_links,
        "object_links": triple.object_links,
    }
    return {
        key: [link.model_dump() for link in links]
        for key, links in link_sets.items()
        if links
    }


class ExporterBase(abc.ABC):
    @property
    @abc.abstractmethod
    def format_name(self) -> str: ...

    @property
    @abc.abstractmethod
    def content_type(self) -> str: ...

    @abc.abstractmethod
    def export(self, job: Job) -> str | bytes:
        """Export job results to the target format."""
