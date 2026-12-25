from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import BaseModel, Field, model_serializer, model_validator


UNION_CONCEPT_FIELDS = ("region", "peer_iri", "peer_label", "peer_branches", "drifted")


class StageEvent(BaseModel):
    stage: str  # "entity_ruler", "reconciliation", "resolution", etc.
    action: str  # "created", "confirmed", "rejected", "enriched", "branch_assigned"
    detail: str = ""
    confidence: float | None = None
    timestamp: str = ""
    reasoning: str = ""


MAX_REVIEW_REVISION = 2**53 - 1
ReviewRevision = Annotated[int, Field(strict=True, ge=0, le=MAX_REVIEW_REVISION)]


class CandidateIdentity(BaseModel):
    candidate_id: str | None = Field(default=None, exclude_if=lambda value: value is None)
    folio_iri: str | None
    folio_label: str | None
    concept_text: str
    annotation_id: str | None = None


# What a removal once wrote over the reader's note.
_OLD_REMOVAL_NOTES = ("Removed as false positive", "Bulk removed as false positive")


class RemovalRecord(BaseModel):
    """Why a tag was removed and how it was rated before, apart from the reader's note."""

    removal_reason: str | None = Field(default=None, exclude_if=lambda value: value is None)
    rating_before_removal: str | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def _move_old_reason(self):
        if self.rating == "dismissed" and self.removal_reason is None and self.comment in _OLD_REMOVAL_NOTES:
            self.removal_reason, self.comment = self.comment, ""
        return self


class FeedbackItem(RemovalRecord):
    id: str = Field(default_factory=lambda: str(uuid4()))
    rating: str  # "up", "down", "dismissed", or "" for a note alone
    stage: str | None = None  # target a specific stage event, or None for whole annotation
    comment: str = ""
    created_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )

    review_primary: CandidateIdentity | None = Field(default=None, exclude_if=lambda value: value is None)
    review_revision: ReviewRevision | None = Field(default=None, exclude_if=lambda value: value is None)
    note_version: int = Field(default=0, ge=0, exclude_if=lambda value: value == 0)


class Span(BaseModel):
    start: int
    end: int
    text: str
    sentence_text: str | None = None


class ReviewCandidate(BaseModel):
    candidate_id: str | None = Field(default=None, frozen=True, exclude_if=lambda value: value is None)


class ConceptMatch(ReviewCandidate):
    concept_text: str
    folio_iri: str | None = None
    folio_label: str | None = None
    folio_definition: str | None = None
    branches: list[str] = Field(default_factory=list)
    branch_color: str | None = None
    confidence: float = 0.0
    source: str = "llm"  # "llm", "entity_ruler", "semantic_ruler", "reconciled"
    match_type: str | None = None  # "preferred" or "alternative" (from EntityRuler)
    state: str = "preliminary"  # "preliminary", "confirmed", "rejected", "backup"
    reason: str | None = None
    sources: list[str] | None = None
    hierarchy_path: list[str] | None = None
    iri_hash: str | None = None
    children_count: int | None = None
    translations: dict[str, str] | None = None
    folio_examples: list[str] | None = None
    folio_notes: list[str] | None = None
    folio_see_also: list[str] | None = None
    folio_source: str | None = None
    folio_alt_labels: list[str] | None = None
    folio_editorial_note: str | None = None
    folio_comment: str | None = None
    folio_description: str | None = None
    folio_history_note: str | None = None
    folio_country: str | None = None
    folio_deprecated: bool | None = None

    region: str | None = None
    peer_iri: str | None = None
    peer_label: str | None = None
    peer_branches: list[str] | None = None
    drifted: bool | None = None

    @model_serializer(mode="wrap")
    def _omit_optional_metadata(self, handler):
        data = handler(self)
        for key in (*UNION_CONCEPT_FIELDS, "reason", "sources"):
            if getattr(self, key) is None:
                data.pop(key, None)
        return data

    @model_validator(mode="before")
    @classmethod
    def _migrate_branch(cls, data):
        if isinstance(data, dict) and "branch" in data and "branches" not in data:
            b = data.pop("branch")
            data["branches"] = [b] if b else []
        return data


ReviewState = Literal["preliminary", "confirmed", "rejected"]
ReviewerVerdict = Literal["unreviewed", "confirmed", "rejected", "swapped"]


class ReviewableTag(BaseModel):
    review_priority: int | None = Field(default=None, exclude_if=lambda value: value is None)
    reviewer_verdict: ReviewerVerdict = Field(
        default="unreviewed", exclude_if=lambda value: value == "unreviewed"
    )


class Annotation(ReviewableTag):
    id: str = Field(default_factory=lambda: str(uuid4()))
    span: Span
    concepts: list[ConceptMatch] = Field(default_factory=list)
    state: str = "preliminary"  # "preliminary", "confirmed", "rejected"
    dismissed_at: str | None = None  # ISO timestamp when user dismissed
    lineage: list[StageEvent] = Field(default_factory=list)
    feedback: list[FeedbackItem] = Field(default_factory=list)
    review_revision: ReviewRevision = Field(default=0, exclude_if=lambda value: value == 0)
    review_original_concepts: list[ConceptMatch] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    review_original_candidates: tuple[ConceptMatch | None, ...] | None = Field(
        default=None, frozen=True, exclude_if=lambda value: value is None
    )


class LayerReviewTag(ReviewableTag):
    reason: str | None = Field(default=None, exclude_if=lambda value: value is None)
    sources: list[str] | None = Field(default=None, exclude_if=lambda value: value is None)
    state: ReviewState | None = Field(default=None, exclude_if=lambda value: value is None)
    review_state_before_reject: ReviewState | None = Field(default=None, exclude_if=lambda value: value is None)
    review_revision: ReviewRevision = Field(default=0, exclude_if=lambda value: value == 0)


class IndividualClassLink(ReviewCandidate):
    """Links an Individual to an OWL Class annotation."""

    annotation_id: str | None = None  # ID of the class Annotation
    folio_iri: str | None = None
    folio_label: str | None = None
    folio_definition: str | None = Field(default=None, exclude_if=lambda value: value is None)
    branch: str = ""
    relationship: str = "instance_of"
    confidence: float = 0.0
    reason: str | None = Field(default=None, exclude_if=lambda value: value is None)
    sources: list[str] | None = Field(default=None, exclude_if=lambda value: value is None)


class Individual(LayerReviewTag):
    """An OWL Individual — a named instance of one or more OWL Classes."""

    id: str = Field(default_factory=lambda: str(uuid4()))
    name: str  # Canonical/normalized name
    mention_text: str  # Exact text from document
    individual_type: str = "named_entity"  # "legal_citation" | "named_entity"
    span: Span
    class_links: list[IndividualClassLink] = Field(default_factory=list)
    confidence: float = 0.0
    source: str = "llm"  # "eyecite" | "citeurl" | "regex" | "spacy_ner" | "llm" | "hybrid"
    normalized_form: str | None = None  # Canonical citation form
    url: str | None = None  # URL from CiteURL normalization
    lineage: list[StageEvent] = Field(default_factory=list)
    feedback: list[FeedbackItem] = Field(default_factory=list)

    alternates: list[IndividualClassLink | None] | None = Field(default=None, exclude_if=lambda value: value is None)
    review_original_candidates: tuple[IndividualClassLink | None, ...] | None = Field(
        default=None, frozen=True, exclude_if=lambda value: value is None
    )
    review_no_primary_class: bool = Field(default=False, exclude_if=lambda value: not value)
    # Null class choices keep their wire representation and carry IDs by slot.
    review_null_candidate_ids: dict[int, str] = Field(default_factory=dict, exclude_if=lambda value: not value)
    review_original_null_candidate_ids: dict[int, str] | None = Field(
        default=None, frozen=True, exclude_if=lambda value: not value,
    )

    @property
    def primary_class_link(self) -> IndividualClassLink | None:
        return self.class_links[0] if self.class_links and not self.review_no_primary_class else None


class TripleLink(BaseModel):
    """Links a triple component (subject/predicate/object) to a FOLIO entity."""

    entity_type: str  # "concept" | "individual" | "property"
    entity_id: str | None = None
    folio_iri: str | None = None
    folio_label: str | None = None
    confidence: float = 0.0


class SPOTriple(BaseModel):
    """A first-class subject-predicate-object triple extracted from text."""

    id: str = Field(default_factory=lambda: str(uuid4()))
    subject: str
    predicate: str
    object: str
    sentence: str
    sentence_index: int = 0
    subject_span: Span | None = None
    predicate_span: Span | None = None
    object_span: Span | None = None
    subject_links: list[TripleLink] = Field(default_factory=list)
    predicate_links: list[TripleLink] = Field(default_factory=list)
    object_links: list[TripleLink] = Field(default_factory=list)
    voice: str = "active"  # "active" | "passive"
    normalized: bool = False  # True if passive was restructured
    confidence: float = 0.0
    source: str = "spacy"
    lineage: list[StageEvent] = Field(default_factory=list)


class SentencePOS(BaseModel):
    """Compact per-sentence POS tag storage."""

    sentence_index: int
    start: int
    end: int
    text: str
    tokens: list[str] = Field(default_factory=list)
    pos_tags: list[str] = Field(default_factory=list)  # NOUN, VERB, ADJ, ...
    fine_tags: list[str] = Field(default_factory=list)  # NN, VBD, JJ, ... (Penn Treebank)
    dep_labels: list[str] = Field(default_factory=list)  # nsubj, ROOT, dobj, ...
    head_indices: list[int] = Field(default_factory=list)


class PropertyCandidate(ReviewCandidate):
    folio_iri: str | None = None
    folio_label: str | None = None
    folio_definition: str | None = None
    folio_examples: list[str] | None = None
    folio_alt_labels: list[str] | None = None
    domain_iris: list[str] = Field(default_factory=list)
    range_iris: list[str] = Field(default_factory=list)
    inverse_of_iri: str | None = None
    inverse_of_label: str | None = None
    confidence: float = 0.0
    source: str = "aho_corasick"
    match_type: str | None = None
    reason: str | None = Field(default=None, exclude_if=lambda value: value is None)
    sources: list[str] | None = Field(default=None, exclude_if=lambda value: value is None)


class PropertyAnnotation(LayerReviewTag):
    """An OWL ObjectProperty match — a verb/relation found in the text."""

    id: str = Field(default_factory=lambda: str(uuid4()))
    property_text: str  # Exact text from document
    folio_iri: str | None = None
    folio_label: str | None = None
    folio_definition: str | None = None
    folio_examples: list[str] | None = None
    folio_alt_labels: list[str] | None = None
    domain_iris: list[str] = Field(default_factory=list)
    range_iris: list[str] = Field(default_factory=list)
    inverse_of_iri: str | None = None
    inverse_of_label: str | None = None
    span: Span
    confidence: float = 0.0
    source: str = "aho_corasick"  # "aho_corasick" | "llm"
    match_type: str | None = None  # "preferred" or "alternative"
    lineage: list[StageEvent] = Field(default_factory=list)
    feedback: list[FeedbackItem] = Field(default_factory=list)

    candidate_id: str | None = Field(default=None, exclude_if=lambda value: value is None)
    alternates: list[PropertyCandidate] | None = Field(default=None, exclude_if=lambda value: value is None)
    review_original_candidates: tuple[PropertyCandidate, ...] | None = Field(
        default=None, frozen=True, exclude_if=lambda value: value is None
    )

    @property
    def primary_candidate(self) -> PropertyCandidate:
        return PropertyCandidate.model_validate(self, from_attributes=True)


def stamp_union_concept(concept: ConceptMatch, service, *, cache=None) -> ConceptMatch:
    """Attach overlap metadata only when resolving through the virtual union."""
    if getattr(service, "ontology_id", None) != "both" or not concept.folio_iri:
        return concept
    iri = concept.folio_iri
    if cache is not None and iri in cache:
        for key, value in cache[iri].items():
            setattr(concept, key, value.copy() if isinstance(value, list) else value)
        return concept
    primary = service.get_concept(iri)
    if primary is None:
        if cache is not None:
            cache[iri] = {}
        return concept
    concept.folio_iri = primary.iri
    concept.iri_hash = primary.iri.rsplit("/", 1)[-1]
    concept.region = getattr(primary, "region", None)
    concept.peer_iri = getattr(primary, "peer_iri", None)
    concept.peer_label = getattr(primary, "peer_label", None)
    concept.drifted = getattr(primary, "drifted", None)
    keys = ("folio_iri", "iri_hash", "region", "peer_iri", "peer_label", "drifted")
    if concept.peer_iri:
        peer = service.service_for_iri(concept.peer_iri).get_concept(concept.peer_iri)
        concept.peer_branches = [peer.branch] if peer and peer.branch else []
        keys += ("peer_branches",)
    if cache is not None:
        fields = {}
        for key in keys:
            value = getattr(concept, key)
            fields[key] = value.copy() if isinstance(value, list) else value
        cache[iri] = fields
    return concept


def stamp_union_dict(d: dict, service, *, cache=None) -> dict:
    """Return the stamped model fields, retaining extra dictionary metadata."""
    return dict(d, **stamp_union_concept(ConceptMatch(**d), service, cache=cache).model_dump())


def stamp_union_annotations(annotations, service) -> None:
    for annotation in annotations:
        for concept in annotation.concepts:
            stamp_union_concept(concept, service)
