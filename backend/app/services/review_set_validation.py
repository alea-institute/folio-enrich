"""Validate seed data before the permissive, backwards-compatible Job models."""

import json
import math
import re

from app.models.annotation import MAX_REVIEW_REVISION
from app.services.web_formats import HEX_COLOR, http_url

_TAG_ID = re.compile(r"[A-Za-z0-9._:-]{1,128}")
_TAG_COLLECTIONS = {"annotations", "properties", "individuals"}
_CONCEPT_COLLECTIONS = {"concepts", "alternates"}
_ID_REFERENCES = {
    "annotation_id", "entity_id", "concept_id", "property_id", "individual_id", "authority_individual_id",
}
_LINK_IRIS = {"folio_iri", "peer_iri", "inverse_of_iri", "peer_base_iri"}
_URL_LISTS = {"folio_see_also", "domain_iris", "range_iris"}
_REQUIRED_REVIEW_SOURCE_KEYS = {"sha256", "placement_version", "document_id", "reply_completion"}
_MAX_REVIEW_SOURCE_DEPTH = 4
_MAX_REVIEW_SOURCE_BYTES = 8 * 1024

# From the pipeline's record_lineage, StageEvent and _lineage_event(s) producers
# and the user actions in routes/enrich.py. StringMatchStage uses the empty
# string when upstream lineage has no stage or action.
_LINEAGE_VALUES = {
    "stage": {
        "", "entity_ruler", "semantic_ruler", "llm_concept", "reconciliation",
        "resolution", "branch_judge", "contextual_rerank", "string_matching",
        "property_extraction", "llm_property_linking", "individual_extraction", "user",
    },
    "action": {
        "", "created", "identified", "confirmed", "kept", "rejected", "pos_adjusted",
        "ner_boosted", "ner_penalized", "branch_assigned", "pos_affinity", "embedding_context",
        "enriched", "coreference", "reranked", "nested_fragments_removed", "dedup_merged",
        "merged", "linked", "user_promotion", "user_rejected", "user_restored",
    },
}


def _check_id(value, field: str) -> None:
    if not isinstance(value, str) or value in (".", "..") or not _TAG_ID.fullmatch(value):
        raise ValueError(f"{field}: expected a nonempty, path-safe ID")


def _check_score(value, field: str) -> None:
    try:
        score = float(value)
    except (TypeError, ValueError, OverflowError):
        score = math.nan
    if isinstance(value, bool) or not 0 <= score <= 1:
        raise ValueError(f"{field}: expected a finite score between 0 and 1")


def _validate_review_source_json(value, field: str, depth: int = 1) -> None:
    if isinstance(value, (dict, list)):
        if depth > _MAX_REVIEW_SOURCE_DEPTH:
            raise ValueError(f"{field}: nesting depth exceeds {_MAX_REVIEW_SOURCE_DEPTH}")
        if isinstance(value, dict) and any(not isinstance(key, str) for key in value):
            raise ValueError(f"{field}: expected string keys")
        children = value.values() if isinstance(value, dict) else value
        for item in children:
            _validate_review_source_json(item, field, depth + 1)
    elif type(value) in (int, float):
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError(f"{field}: expected a finite number")
        if (isinstance(value, int) or value.is_integer()) and abs(value) > MAX_REVIEW_REVISION:
            raise ValueError(f"{field}: expected a JavaScript-safe integer")
    elif value is not None and not isinstance(value, (str, bool)):
        raise ValueError(f"{field}: expected a JSON value")


def _validate_review_source(value, field: str) -> None:
    if not isinstance(value, dict):
        raise ValueError(f"{field}: expected a JSON object")
    if missing := _REQUIRED_REVIEW_SOURCE_KEYS.difference(value):
        raise ValueError(f"{field}: missing required keys: {', '.join(sorted(missing))}")
    digest = value["sha256"]
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError(f"{field}.sha256: expected 64 lowercase hexadecimal characters")
    version = value["placement_version"]
    if type(version) is not int or not 0 <= version <= MAX_REVIEW_REVISION:
        raise ValueError(f"{field}.placement_version: expected a nonnegative JavaScript-safe integer")
    if not isinstance(value["document_id"], str) or not value["document_id"]:
        raise ValueError(f"{field}.document_id: expected nonempty text")
    replies = value["reply_completion"]
    if not isinstance(replies, dict) or any(reply is not None and type(reply) is not bool for reply in replies.values()):
        raise ValueError(f"{field}.reply_completion: expected an object with boolean or null values")

    _validate_review_source_json(value, field)  # The binding object is the first container level.
    try:
        # Measure the compact UTF-8 representation used in the review export.
        encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError(f"{field}: expected strings encodable as UTF-8") from exc
    if len(encoded) > _MAX_REVIEW_SOURCE_BYTES:
        raise ValueError(f"{field}: serialized size exceeds {_MAX_REVIEW_SOURCE_BYTES} bytes")


def validate_seed_fields(record: dict) -> None:
    """Check explicit IDs and normalize external fields, including raw metadata."""
    record.pop("review_candidates_initialized", None)
    record.pop("review_export_revision", None)
    seen_ids: set[str] = set()

    def visit(value, path: tuple, collection: str = "") -> None:
        if isinstance(value, list):
            for index, item in enumerate(value):
                visit(item, (*path, index), collection)
            return
        field = ".".join(map(str, path))
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError(f"{field}: expected a finite number")
        if not isinstance(value, dict):
            return

        tag = len(path) == 3 and path[0] == "result" and collection in _TAG_COLLECTIONS
        candidate = (len(path) == 5 and path[0] == "result" and path[1] in _TAG_COLLECTIONS
                     and collection in _CONCEPT_COLLECTIONS)
        # External producers may supply a legacy id, separate from the server's candidate_id.
        if tag or (candidate and "id" in value):
            tag_id = value.get("id")
            _check_id(tag_id, f"{field}.id")
            if tag_id in seen_ids:
                raise ValueError(f"{field}.id: duplicate ID")
            seen_ids.add(tag_id)

        if tag:
            value.pop("review_original_candidates", None)
            value.pop("review_original_concepts", None)
            value.pop("review_null_candidate_ids", None)
            value.pop("review_original_null_candidate_ids", None)
        if tag or candidate or collection == "class_links":
            value.pop("candidate_id", None)

        for key, item in list(value.items()):
            location = f"{field}.{key}" if field else key
            if path == ("result", "metadata") and key == "review_source":
                _validate_review_source(item, location)  # Do not normalize keys inside this opaque binding.
            elif tag and key == "review_revision":
                if type(item) is not int or not 0 <= item <= MAX_REVIEW_REVISION:
                    raise ValueError(f"{location}: expected a nonnegative JavaScript-safe integer")
            elif collection in {"lineage", "_lineage_events", "_lineage_event"} and key in _LINEAGE_VALUES:
                if not isinstance(item, str) or item not in _LINEAGE_VALUES[key]:
                    value[key] = ""
            elif key in _LINK_IRIS or key in {"url", "uri"} or key.endswith(("_url", "_uri")):
                value[key] = http_url(item)
            elif key in _URL_LISTS and isinstance(item, list):
                value[key] = [url for link in item if (url := http_url(link)) is not None]
                if key == "folio_see_also" and not value[key]:
                    value[key] = None
            elif path == ("result",) and key == "base_iri":
                if (url := http_url(item)) is None:
                    del value[key]  # JobResult supplies a default for this required field.
                else:
                    value[key] = url
            elif item is not None and (key == "color" or key.endswith("_color")):
                if not isinstance(item, str) or not HEX_COLOR.fullmatch(item):
                    raise ValueError(f"{location}: expected a hex color")
            elif item is not None and (key in {"confidence", "score"} or key.endswith(("_confidence", "_score"))):
                _check_score(item, location)
            else:
                if item is not None and key in _ID_REFERENCES:
                    _check_id(item, location)
                visit(item, (*path, key), key)

    visit(record, ())
