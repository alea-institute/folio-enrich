"""A large job is read and written in pieces, and nothing about it changes."""

import gc
import json
import math

import pytest

from app.models.annotation import (
    Annotation,
    ConceptMatch,
    FeedbackItem,
    Individual,
    PropertyAnnotation,
    Span,
    SPOTriple,
    StageEvent,
)
from app.models.document import CanonicalText, DocumentInput, TextChunk
from app.models.job import Job, JobStatus, PostJobState, ReviewOperation
from app.storage.job_store import JobStore
from folio_propositions import ActorRef, Disposition, Proposition

# Text that would end a list, start one, or name a field, were it not escaped.
NASTY = 'a\n    ]\n  }\n      },\n"result": {\n    "metadata": {}, "annotations": [] \\" é 😀 \u2028 \\'
SPAN = Span(start=0, end=6, text="tenant", sentence_text=NASTY)


def _tag(i: int) -> Annotation:
    return Annotation(
        id=f"a{i}", span=SPAN, state="confirmed",
        concepts=[ConceptMatch(concept_text=NASTY, folio_iri=f"https://x/{i}/{k}", branches=["Actor"],
                               confidence=0.1 + 0.2, translations={"fr": "é"}) for k in range(3)],
        lineage=[StageEvent(stage="user", action="user_rejected", detail=NASTY)],
        feedback=[FeedbackItem(id="f", rating="up", comment=NASTY, created_at="2026-01-01")],
    )


def _job(tags: int = 3, **fields) -> Job:
    job = Job(input=DocumentInput(content=NASTY, filename="a.txt"), status=JobStatus.COMPLETED, **fields)
    result = job.result
    result.canonical_text = CanonicalText(
        full_text=NASTY, chunks=[TextChunk(text=NASTY, start_offset=0, end_offset=3, chunk_index=0)],
    )
    result.annotations = [_tag(i) for i in range(tags)]
    result.individuals = [Individual(id=f"i{i}", name=NASTY, mention_text="x", span=SPAN) for i in range(2)]
    result.properties = [PropertyAnnotation(id="p", property_text=NASTY, span=SPAN)]
    result.triples = [SPOTriple(id="t", subject="a", predicate="b", object="c", sentence=NASTY)]
    result.propositions = [
        Proposition(id=f"q{i}", text=NASTY, proposition_type="Legal Proposition", start_char=0, end_char=3,
                    disposition=Disposition.ACCEPTED, asserter=ActorRef(role="court"), validator=None)
        for i in range(2)
    ]
    result.metadata = {
        "objects": [{"a": NASTY, "metadata": {}, "annotations": [], "deep": [[1], [{"b": []}]]}, {}, {"c": 1}],
        "strings": [NASTY, "b"], "numbers": [1, 2.5, 1e300, 10**25], "mixed": [{"a": 1}, "x", None, [1]],
        "text_first": ["x", {"a": 1}, {"b": 2}], "empty": [], "none": None, "flag": True,
        "object": {"list": [1, {"annotations": [{"x": 1}]}], "empty": {}}, NASTY: [{"a": 1}, {"b": 2}],
    }
    return job


def _empty() -> Job:
    return Job()


def _review_set() -> Job:
    return _job(
        review_set="Set", review_set_source="s.json", review_candidates_initialized=True,
        post_job=PostJobState(last_push_report={"annotations": [], "metadata": {}}),
        review_operations={"k": ReviewOperation(
            outcome="committed", result={"result": {}, "annotations": [], "metadata": {}},
        )},
    )


@pytest.mark.parametrize("make", [_empty, _job, _review_set], ids=["empty", "full", "review-set"])
async def test_a_saved_job_is_unchanged(tmp_path, make):
    job = make()
    store = JobStore(tmp_path)
    await store.save(job)
    path = tmp_path / f"{job.id}.json"
    whole = job.model_dump_json(indent=2)
    assert path.read_text(encoding="utf-8") == whole

    loaded, expected = await store.load(job.id), Job.model_validate_json(whole)
    assert loaded == expected
    assert loaded.model_dump_json() == expected.model_dump_json()
    assert loaded.result.model_fields_set == expected.result.model_fields_set
    assert list(loaded.result.metadata) == list(expected.result.metadata)


@pytest.mark.parametrize("indent", [None, 2, 4])
async def test_other_layouts_still_load(tmp_path, indent):
    job = _job()
    path = tmp_path / f"{job.id}.json"
    path.write_text(json.dumps(job.model_dump(mode="json"), indent=indent), encoding="utf-8")
    assert await JobStore(tmp_path).load(job.id) == Job.model_validate_json(job.model_dump_json())


async def test_a_number_json_cannot_hold_saves_as_null(tmp_path):
    job = _job()
    job.result.metadata = {"scores": [math.nan, {"x": math.inf}], "one": math.nan}
    store = JobStore(tmp_path)
    await store.save(job)
    assert (tmp_path / f"{job.id}.json").read_text(encoding="utf-8") == job.model_dump_json(indent=2)


async def test_an_invalid_tag_is_reported_with_its_place(tmp_path):
    job = _job()
    data = job.model_dump(mode="json")
    data["result"]["annotations"][1]["span"]["start"] = "here"
    (tmp_path / f"{job.id}.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    with pytest.raises(ValueError, match=r"result\.annotations\.1\.span\.start"):
        await JobStore(tmp_path).load(job.id)


@pytest.fixture
def largest_call(monkeypatch):
    """The longest text that one call on a whole job reads or writes."""
    longest = {"read": 0, "write": 0}
    parse, dump = Job.model_validate_json.__func__, Job.model_dump_json

    def validate(cls, text, **options):
        longest["read"] = max(longest["read"], len(text))
        return parse(cls, text, **options)

    def write(self, **options):
        text = dump(self, **options)
        longest["write"] = max(longest["write"], len(text))
        return text

    monkeypatch.setattr(Job, "model_validate_json", classmethod(validate))
    monkeypatch.setattr(Job, "model_dump_json", write)
    return longest


async def test_no_single_call_handles_every_tag(tmp_path, largest_call):
    """Pydantic holds the interpreter lock for one call, so its size is the stall."""
    job = _job(500)
    job.result.metadata["ruler_concepts"] = [{"text": NASTY, "i": i} for i in range(500)]
    store = JobStore(tmp_path)
    await store.save(job)
    size = (tmp_path / f"{job.id}.json").stat().st_size
    assert await store.load_to_read(job.id) == job
    assert largest_call["read"] < size / 20
    assert largest_call["write"] < size / 20


async def test_the_reply_is_written_in_pieces_too(tmp_path, monkeypatch, client, largest_call):
    from app.api.routes import enrich

    store = JobStore(tmp_path)
    monkeypatch.setattr(enrich, "_job_store", store)
    job = _job(500)
    await store.save(job)
    reply = await client.get(f"/enrich/{job.id}")
    assert reply.status_code == 200
    assert largest_call["write"] < len(reply.content) / 20
    assert reply.content.decode() == enrich.JobResponse.model_validate(job, from_attributes=True).model_dump_json()


async def test_loading_does_not_scan_the_job_for_garbage(tmp_path):
    """A collection scans objects with the interpreter lock held, and finds nothing."""
    job = _job(2000)
    store = JobStore(tmp_path)
    await store.save(job)
    collections = []

    def watch(phase, info):
        if phase == "start":
            collections.append(info["generation"])

    gc.callbacks.append(watch)
    try:
        loaded = await store.load(job.id)
    finally:
        gc.callbacks.remove(watch)
    assert len(loaded.result.annotations) == 2000
    assert len(collections) < 5  # Without the pause, one for every 2,000 new objects.
    assert gc.isenabled()
    assert gc.get_freeze_count() == 0
