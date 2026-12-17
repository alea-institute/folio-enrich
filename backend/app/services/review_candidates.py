"""Assign review candidate IDs and upgrade saved review provenance."""

from collections import defaultdict, deque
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


def _candidate_id(job_id: UUID, layer: str, tag_id: str, position: int, content: dict | None, *, saved=False) -> str:
    identity = [str(job_id), layer, tag_id, position, content]
    if saved:
        identity.append("saved")
    encoded = json.dumps(identity, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return sha256(encoded.encode()).hexdigest()


def _record(candidate: ReviewCandidate | None) -> dict | None:
    return candidate.model_dump(mode="json", exclude={"candidate_id"}) if candidate is not None else None


def _match_key(candidate: ReviewCandidate | None) -> str:
    # Merged main changed class pipeline state when it swapped the candidates.
    record = _record(candidate)
    if record is not None:
        record.pop("state", None)
    return json.dumps(record, sort_keys=True)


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


def initialize_review_candidates(job: Job, seed: dict | None = None) -> bool:
    if not job.review_set or job.review_candidates_initialized:
        return False
    if not (job.result.annotations or job.result.properties or job.result.individuals):
        return False

    for layer in ("annotations", "properties", "individuals"):
        tags = getattr(job.result, layer)
        for index, tag in enumerate(tags):
            current = candidates(tag)
            if seed is not None:
                originals = current
                raw = _seed_records(layer, seed[layer][index])
            else:
                originals = tag.review_original_candidates
                if isinstance(tag, Annotation) and originals is None:
                    originals = tag.review_original_concepts
                    if (originals is None and tag.reviewer_verdict != "swapped"
                            and not any(event.action == "user_promotion" for event in tag.lineage)):
                        # Class confirm/reject/restore on merged main never edited candidates.
                        originals = current
                if isinstance(tag, PropertyAnnotation) and originals and any(
                    not {"confidence", "source"} <= item.model_fields_set for item in originals
                ):
                    originals = None
                raw = [_record(candidate) for candidate in originals or ()]

            snapshot = None
            original_null_ids = {}
            if originals is not None:
                identified_originals = []
                for pos, item in enumerate(originals):
                    identity = _candidate_id(job.id, layer, tag.id, pos, raw[pos])
                    if item is None:
                        original_null_ids[pos] = identity
                    identified_originals.append(
                        item.model_copy(update={"candidate_id": identity}, deep=True) if item is not None else None
                    )
                snapshot = tuple(identified_originals) or (None,)

            saved_ids = defaultdict(deque)
            if seed is None:
                for pos, original in enumerate(snapshot or ()):
                    identity = original.candidate_id if original is not None else original_null_ids.get(pos)
                    if identity is not None:
                        saved_ids[_match_key(original)].append((identity, original))

            identified = []
            null_ids = {}
            for pos, item in enumerate(current):
                if seed is not None:
                    identity = snapshot[pos].candidate_id if item is not None else original_null_ids[pos]
                elif matches := saved_ids.get(_match_key(item)):
                    identity, original = matches.popleft()
                    if isinstance(tag, Annotation):
                        item = original
                else:
                    identity = _candidate_id(job.id, layer, tag.id, pos, _record(item), saved=True)
                if item is None:
                    null_ids[pos] = identity
                identified.append(item.model_copy(update={"candidate_id": identity}) if item is not None else None)

            updates = {"review_original_candidates": snapshot}
            if isinstance(tag, Annotation):
                updates["concepts"] = identified
            elif isinstance(tag, PropertyAnnotation):
                updates["candidate_id"] = identified[0].candidate_id
            else:
                offset = int(tag.primary_class_link is not None)
                secondary = tag.class_links[offset:]
                raw_links = seed[layer][index].get("class_links", [])[offset:] if seed is not None else None
                updates["class_links"] = ([identified[0]] if offset else []) + [
                    link.model_copy(update={"candidate_id": _candidate_id(
                        job.id, layer, tag.id, len(current) + pos,
                        _seed_content(raw_links[pos]) if raw_links is not None else _record(link), saved=seed is None,
                    )}) for pos, link in enumerate(secondary)
                ]
                updates["review_null_candidate_ids"] = null_ids
                updates["review_original_null_candidate_ids"] = original_null_ids or None
            if not isinstance(tag, Annotation) and tag.alternates is not None:
                updates["alternates"] = identified[1:]
            tags[index] = tag.model_copy(update=updates)

    job.review_candidates_initialized = True
    return True
