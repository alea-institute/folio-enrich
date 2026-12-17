"""Assign stable candidate IDs to freshly imported review sets."""

from hashlib import sha256
import json
from uuid import UUID

from app.models.annotation import Annotation, Individual, PropertyAnnotation, PropertyCandidate, ReviewCandidate
from app.models.job import Job


def candidates(tag: Annotation | PropertyAnnotation | Individual) -> list[ReviewCandidate | None]:
    if isinstance(tag, Annotation):
        return tag.concepts
    primary = tag.primary_candidate if isinstance(tag, PropertyAnnotation) else tag.primary_class_link
    return [primary, *(tag.alternates or [])]


def candidate_id_at(tag: Annotation | PropertyAnnotation | Individual, index: int) -> str | None:
    candidate = candidates(tag)[index]
    if candidate is not None:
        return candidate.candidate_id
    return tag.review_null_candidate_ids.get(index)


def _candidate_id(job_id: UUID, layer: str, tag_id: str, position: int, content: dict | None) -> str:
    identity = [str(job_id), layer, tag_id, position, content]
    encoded = json.dumps(identity, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return sha256(encoded.encode()).hexdigest()


def _seed_records(layer: str, raw: dict) -> list[dict | None]:
    if layer == "annotations":
        return [_seed_content(item) for item in raw.get("concepts", [])]
    if layer == "properties":
        primary = {field: raw[field] for field in PropertyCandidate.model_fields if field in raw}
    else:
        links = raw.get("class_links", [])
        primary = links[0] if links and not raw.get("review_no_primary_class") else None
    return [_seed_content(item) for item in [primary, *(raw.get("alternates") or [])]]


def _seed_content(item: dict | None) -> dict | None:
    return {key: value for key, value in item.items() if key != "candidate_id"} if item is not None else None


def initialize_review_candidates(job: Job, seed: dict) -> None:
    for layer in ("annotations", "properties", "individuals"):
        tags = getattr(job.result, layer)
        for index, tag in enumerate(tags):
            current = candidates(tag)
            raw = _seed_records(layer, seed[layer][index])
            identified = []
            null_ids = {}
            for pos, item in enumerate(current):
                identity = _candidate_id(job.id, layer, tag.id, pos, raw[pos])
                if item is None:
                    null_ids[pos] = identity
                identified.append(item.model_copy(update={"candidate_id": identity}) if item is not None else None)

            updates = {"review_original_candidates": tuple(
                item.model_copy(deep=True) if item is not None else None for item in identified
            ) or (None,)}
            if isinstance(tag, Annotation):
                updates["concepts"] = identified
            elif isinstance(tag, PropertyAnnotation):
                updates["candidate_id"] = identified[0].candidate_id
            else:
                offset = int(tag.primary_class_link is not None)
                raw_links = seed[layer][index].get("class_links", [])[offset:]
                updates["class_links"] = ([identified[0]] if offset else []) + [
                    link.model_copy(update={"candidate_id": _candidate_id(
                        job.id, layer, tag.id, len(current) + pos, _seed_content(raw_links[pos]),
                    )}) for pos, link in enumerate(tag.class_links[offset:])
                ]
                updates["review_null_candidate_ids"] = null_ids
                updates["review_original_null_candidate_ids"] = null_ids.copy() or None
            if not isinstance(tag, Annotation) and tag.alternates is not None:
                updates["alternates"] = identified[1:]
            tags[index] = tag.model_copy(update=updates)

    job.review_candidates_initialized = True
