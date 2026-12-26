"""An edit of one tag reads and writes that tag, and leaves the file a full save would write."""

import json
from uuid import uuid4

import pytest

from app.api.routes import enrich, feedback
from app.models.annotation import Annotation, ConceptMatch, Individual, Span
from app.models.document import DocumentInput
from app.models.job import Job, JobStatus, PostJobState
from app.storage import job_json, job_store
from app.storage.feedback_store import FeedbackStore
from app.storage.job_store import JobStore

RENT, LEASE = "https://x/rent?a=\"é\"&b", "https://x/lease"
# Text that looks like the file's own structure.
TRICKY = '"id": "t3"\n      },\n    ],\n  }\n  "result": {\n "annotations": [ \\" é \u2028'


def make_job() -> Job:
    job = Job(status=JobStatus.COMPLETED, input=DocumentInput(content=TRICKY))
    job.result.metadata = {"annotations": [{"id": "t1"}], "note": TRICKY}
    job.result.annotations = [
        Annotation(
            id=f"t{n}", state="confirmed", span=Span(start=n, end=n + 4, text="rent", sentence_text=TRICKY),
            concepts=[ConceptMatch(concept_text=TRICKY, folio_iri=iri, folio_label="x", confidence=0.1 + n / 7)
                      for iri in ((RENT, LEASE) if n % 3 else (LEASE, RENT))],
        ) for n in range(30)
    ]
    job.result.individuals = [Individual(id="t1", name="t1", mention_text="t1", span=Span(start=0, end=2, text="t1"))]
    return job


@pytest.fixture
def stores(tmp_path, monkeypatch):
    store = JobStore(tmp_path / "jobs")
    monkeypatch.setattr(enrich, "_job_store", store)
    monkeypatch.setattr(feedback, "_job_store", store)
    monkeypatch.setattr(feedback, "_feedback_store", FeedbackStore(tmp_path / "feedback"))
    return store


@pytest.fixture
def parsed(monkeypatch):
    """The ids of the tags that an edit parses."""
    ids = []
    real = Annotation.model_validate_json.__func__

    def count(cls, text, **options):
        tag = real(cls, text, **options)
        ids.append(tag.id)
        return tag

    monkeypatch.setattr(Annotation, "model_validate_json", classmethod(count))
    return ids


EDITS = {
    "reject": ("/enrich/{}/annotations/t1/reject", None, 30),
    "restore": ("/enrich/{}/annotations/t1/restore", None, 1),
    "promote": ("/enrich/{}/annotations/t1/promote", {"concept_index": 1}, 1),
    "bulk": ("/enrich/{}/annotations/bulk-reject", {"folio_iri": RENT}, 30),
    "cascade": ("/enrich/{}/cascade-promote", {"old_iri": RENT, "new_iri": LEASE}, 30),
    "rate": ("/feedback", {"annotation_id": "t1", "rating": "down", "comment": TRICKY}, 1),
}


async def edit(client, job, name):
    path, body, _ = EDITS[name]
    if name == "rate":
        body = {**body, "job_id": str(job.id)}
    reply = await client.post(path.format(job.id), json=body)
    assert reply.status_code in (200, 201), reply.text
    return reply.json()


@pytest.mark.parametrize("name", EDITS)
async def test_the_file_is_what_a_full_save_writes(client, stores, name):
    job = make_job()
    if name == "restore":
        job.result.annotations[1].state = "rejected"
    await stores.save(job)
    path = stores._job_path(job.id)
    before = path.read_text(encoding="utf-8")
    await edit(client, job, name)
    after = path.read_text(encoding="utf-8")
    assert after != before
    # Reading and writing the whole job changes nothing more.
    assert after == job_json.dump_job(Job.model_validate_json(after), indent=2)
    kept = {tag["id"]: tag for tag in json.loads(before)["result"]["annotations"]}
    changed = [tag["id"] for tag in json.loads(after)["result"]["annotations"] if tag != kept[tag["id"]]]
    many = [f"t{n}" for n in range(30) if n % 3]
    assert changed == (many if name in ("bulk", "cascade") else ["t1"])


@pytest.mark.parametrize("name", ["restore", "promote", "rate"])
async def test_an_edit_parses_only_its_tag(client, stores, parsed, name):
    job = make_job()
    job.result.annotations[1].state = "rejected"
    # Without the lookalike text, one tag has the id.
    for tag in job.result.annotations:
        tag.span.sentence_text = "The tenant pays rent."
        for concept in tag.concepts:
            concept.concept_text = "rent"
    await stores.save(job)
    await edit(client, job, name)
    assert set(parsed) == {"t1"}


async def test_a_removal_counts_the_same_concept(client, stores, parsed):
    job = make_job()
    for n, tag in enumerate(job.result.annotations):
        tag.concepts = tag.concepts[:1] if n < 6 else [ConceptMatch(concept_text="y", folio_iri="https://x/other")]
        tag.span.sentence_text = ""
        for concept in tag.concepts:
            concept.concept_text = "rent"
    await stores.save(job)
    reply = await edit(client, job, "reject")
    assert (reply["same_concept_count"], reply["folio_iri"]) == (3, RENT)
    assert set(parsed) == {"t1", "t2", "t4", "t5"}


@pytest.mark.parametrize("layout", ["compact", "no tags"])
async def test_another_layout_takes_the_full_path(client, stores, layout):
    job = make_job()
    if layout == "no tags":
        job.result.annotations = []
    await stores.save(job)
    path = stores._job_path(job.id)
    if layout == "compact":
        path.write_text(job.model_dump_json(), encoding="utf-8")
        assert (await edit(client, job, "reject"))["status"] == "rejected"
        assert (await stores.load(job.id)).result.annotations[1].state == "rejected"
    else:
        reply = await client.post(f"/enrich/{job.id}/annotations/t1/reject")
        assert (reply.status_code, reply.json()["detail"]) == (404, "Annotation not found")


async def test_a_job_stopped_by_a_sweep(client, stores):
    job = make_job()
    await stores.save(job)
    path = stores._job_path(job.id)
    job_store._fail_job(path, json.loads(path.read_text(encoding="utf-8")), "stopped")  # Escapes the é.
    assert (await edit(client, job, "bulk"))["updated_count"] == 20
    assert (await stores.load(job.id)).error == "stopped"


@pytest.mark.parametrize("name", ["reject", "restore", "promote", "rate"])
async def test_missing_tag_and_job(client, stores, name):
    job = make_job()
    await stores.save(job)
    path, body, _ = EDITS[name]
    for job_id, tag, detail in ((job.id, "nope", "Annotation not found"), (uuid4(), "t1", "Job not found")):
        send = {**body, "annotation_id": tag, "job_id": str(job_id)} if name == "rate" else body
        reply = await client.post(path.format(job_id).replace("/t1/", f"/{tag}/"), json=send)
        assert (reply.status_code, reply.json()["detail"]) == (404, detail)


async def test_a_save_between_the_read_and_the_lock_is_not_lost(client, stores, monkeypatch):
    job = make_job()
    await stores.save(job)
    path = stores._job_path(job.id)
    real, reads = job_store._read_tag_texts, []

    def read(target):
        found = real(target)
        if not reads:
            job.result.metadata["late"] = True
            job_store._write_job_atomically(path, job_json.dump_job(job, indent=2))
        reads.append(target)
        return found

    monkeypatch.setattr(job_store, "_read_tag_texts", read)
    await edit(client, job, "reject")
    saved = await stores.load(job.id)
    assert len(reads) == 2
    assert (saved.result.metadata["late"], saved.result.annotations[1].state) == (True, "rejected")


async def test_an_unsaved_push_state_is_not_lost(client, stores, monkeypatch):
    job = make_job()
    await stores.save(job)
    monkeypatch.setitem(job_store._POST_JOB_LATEST, str(job.id), PostJobState(revision=7))
    await edit(client, job, "reject")
    assert (await stores.load(job.id)).post_job.revision == 7


async def test_a_pipeline_save_keeps_the_edit(client, stores):
    job = make_job()
    await stores.save(job)
    await edit(client, job, "reject")
    await edit(client, job, "rate")
    job.result.metadata["late"] = True
    await stores.save(job)  # The pipeline's copy predates both edits.
    tag = (await stores.load(job.id)).result.annotations[1]
    assert (tag.state, tag.feedback[0].comment) == ("rejected", TRICKY)
