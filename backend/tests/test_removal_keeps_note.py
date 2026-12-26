"""Removing a tag keeps the reader's note, and says why the tag went in a field of its own."""

import csv
import io

import pytest

from app.api.routes import enrich, feedback
from app.models.annotation import Annotation, ConceptMatch, FeedbackItem, Span
from app.models.feedback import FeedbackEntry
from app.models.job import Job, JobStatus
from app.storage.feedback_store import FeedbackStore
from app.storage.job_store import JobStore

IRI = "https://x/rent"
REASONS = {"reject": "Removed as false positive", "bulk": "Bulk removed as false positive"}


@pytest.fixture
async def job(tmp_path, monkeypatch) -> Job:
    store = JobStore(tmp_path / "jobs")
    monkeypatch.setattr(enrich, "_job_store", store)
    monkeypatch.setattr(feedback, "_job_store", store)
    monkeypatch.setattr(feedback, "_feedback_store", FeedbackStore(tmp_path / "feedback"))
    job = Job(status=JobStatus.COMPLETED)
    job.result.annotations = [
        Annotation(id=name, span=Span(start=0, end=4, text="rent"), state="confirmed",
                   concepts=[ConceptMatch(concept_text="rent", folio_iri=IRI, folio_label="Rent")])
        for name in ("noted", "plain")
    ]
    await store.save(job)
    return job


@pytest.fixture
def ask(client, job):
    async def ask(path, body=None):
        reply = await client.post(path.format(job=job.id), json=body)
        assert reply.status_code in (200, 201), reply.text
        return reply.json()
    return ask


@pytest.fixture
def saved(client, job):
    async def saved(name="noted"):
        tags = (await client.get(f"/enrich/{job.id}")).json()["result"]["annotations"]
        return next(tag for tag in tags if tag["id"] == name)["feedback"]
    return saved


def rate(job, rating="down", comment="Wrong party — see § 2"):
    return {"job_id": str(job.id), "annotation_id": "noted", "rating": rating, "comment": comment}


async def remove(ask, how):
    if how == "bulk":
        await ask("/enrich/{job}/annotations/bulk-reject", {"folio_iri": IRI})
    else:
        await ask("/enrich/{job}/annotations/noted/reject")


@pytest.mark.parametrize("how", REASONS)
async def test_removal_keeps_the_note(client, job, ask, saved, how):
    await ask("/feedback", rate(job))
    await remove(ask, how)
    [item] = await saved()
    assert (item["rating"], item["comment"], item["removal_reason"]) == ("dismissed", "Wrong party — see § 2", REASONS[how])
    insights = (await client.get(f"/feedback/insights/{job.id}")).json()
    entry = next(e for e in insights["recent_feedback"] if e["annotation_id"] == "noted")
    assert (entry["comment"], entry["removal_reason"]) == ("Wrong party — see § 2", REASONS[how])


@pytest.mark.parametrize("how", REASONS)
async def test_undo_brings_back_the_rating_and_note(client, job, ask, saved, how):
    await ask("/feedback", rate(job))
    await remove(ask, how)
    reply = await ask("/enrich/{job}/annotations/noted/restore")
    [item] = await saved()
    assert reply["feedback"] == [item]
    assert (item["rating"], item["comment"]) == ("down", "Wrong party — see § 2")
    assert "removal_reason" not in item and "rating_before_removal" not in item
    insights = (await client.get(f"/feedback/insights/{job.id}")).json()
    assert (insights["thumbs_down"], insights["total_feedback"]) == (1, 1 + (how == "bulk"))


async def test_a_note_written_after_removal_keeps_the_reason(client, job, ask, saved):
    await remove(ask, "reject")
    [item] = await saved()
    assert (item["comment"], item["removal_reason"]) == ("", REASONS["reject"])
    await ask("/feedback", rate(job, "dismissed", "Defined term, not a party"))
    [item] = await saved()
    assert (item["comment"], item["removal_reason"]) == ("Defined term, not a party", REASONS["reject"])
    await ask("/enrich/{job}/annotations/noted/restore")
    [item] = await saved()
    assert (item["rating"], item["comment"]) == ("", "Defined term, not a party")
    insights = (await client.get(f"/feedback/insights/{job.id}")).json()
    assert (insights["total_feedback"], insights["by_stage"]) == (1, {})


async def test_undo_without_a_rating_leaves_nothing(job, ask, saved):
    await remove(ask, "reject")
    assert (await ask("/enrich/{job}/annotations/noted/restore"))["feedback"] == []
    assert await saved() == []


async def test_removing_twice_remembers_the_first_rating(job, ask, saved):
    await ask("/feedback", rate(job, "up"))
    for _ in range(2):
        await remove(ask, "reject")
        await ask("/enrich/{job}/annotations/noted/restore")
    assert (await saved())[0]["rating"] == "up"


@pytest.mark.parametrize("reason", REASONS.values())
def test_an_old_removal_reads_as_a_reason(reason):
    old = {"id": "1", "rating": "dismissed", "comment": reason}
    item = FeedbackItem.model_validate(old)
    entry = FeedbackEntry.model_validate({**old, "job_id": "j", "annotation_id": "a"})
    assert [(x.comment, x.removal_reason) for x in (item, entry)] == [("", reason)] * 2
    kept = FeedbackItem.model_validate({**old, "rating": "down"})
    assert (kept.comment, kept.removal_reason) == (reason, None)


async def test_the_feedback_download_has_the_reason_last(job, ask):
    await ask("/feedback", rate(job))
    await remove(ask, "reject")
    reply = await feedback.export_feedback("csv")
    header, row = csv.reader(io.StringIO(reply.body.decode()))
    assert header[-1] == "removal_reason"
    assert (row[header.index("comment")], row[-1]) == ("Wrong party — see § 2", REASONS["reject"])
