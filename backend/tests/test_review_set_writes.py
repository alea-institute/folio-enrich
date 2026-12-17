import asyncio
from uuid import UUID, uuid4

import pytest

from app.api.routes import enrich, feedback
from app.config import settings
from app.storage.feedback_store import FeedbackStore
from tests.test_review_sets import JOB_ID, JOB_URL, review_precondition


@pytest.fixture
async def seeded_reviews(monkeypatch, job_store, tmp_path):
    from app.services.review_sets import seed_review_sets

    monkeypatch.setattr(enrich, "_job_store", job_store)
    monkeypatch.setattr(feedback, "_job_store", job_store)
    monkeypatch.setattr(feedback, "_feedback_store", FeedbackStore(tmp_path / "feedback"))
    for name in ("annotation_token", "admin_token", "cf_access_team_domain"):
        monkeypatch.setattr(settings, name, "")
    await seed_review_sets(job_store)
    return job_store


async def get_tag(client, tag_id="force"):
    job = (await client.get(JOB_URL)).json()
    return next(tag for tag in job["result"]["annotations"] if tag["id"] == tag_id)


@pytest.mark.parametrize("action", [
    "confirm", "reject", "restore", "promote", "cascade-promote", "bulk-reject", "feedback",
    "post-job", "review/complete",
])
async def test_review_set_write_requires_scoped_access(action, seeded_reviews, client, monkeypatch):
    tag = await get_tag(client)
    iri = tag["concepts"][0]["folio_iri"]
    next_iri = tag["concepts"][1]["folio_iri"]
    payload = {
        "confirm": review_precondition(tag),
        "reject": review_precondition(tag),
        "promote": {**review_precondition(tag), "concept_index": 1},
        "cascade-promote": {"old_iri": iri, "new_iri": next_iri},
        "bulk-reject": {"folio_iri": iri},
        "feedback": {"job_id": JOB_ID, "annotation_id": "force", "rating": "up"},
        "post-job": {"review_before_continuing": True},
    }.get(action)
    if action == "feedback":
        route = "/feedback"
    elif action in {"cascade-promote", "post-job", "review/complete"}:
        route = f"{JOB_URL}/{action}"
    elif action == "bulk-reject":
        route = f"{JOB_URL}/annotations/{action}"
    else:
        route = f"{JOB_URL}/annotations/force/{action}"
    method = "PATCH" if action == "post-job" else "POST"
    if action == "restore":
        assert (await client.post(f"{JOB_URL}/annotations/force/reject", json=review_precondition(tag))).status_code == 200
    if action == "review/complete":
        assert (await client.patch(f"{JOB_URL}/post-job", json={"review_before_continuing": True})).status_code == 200

    monkeypatch.setattr(settings, "annotation_token", "synthetic-review-access")
    before = (await client.get(JOB_URL)).json()
    for headers in ({}, {"X-Annotation-Token": "wrong"}):
        refused = await client.request(method, route, json=payload, headers=headers)
        assert refused.status_code == 403, refused.text
    assert (await client.get(JOB_URL)).json() == before
    assert await feedback._feedback_store.list_all() == []

    client.cookies.set("folio_annotation_access", "synthetic-review-access")
    refused = await client.request(method, route, json=payload, headers={"Origin": "https://other.test"})
    assert refused.status_code == 403, refused.text
    allowed = await client.request(method, route, json=payload, headers={"Origin": "http://test"})
    assert allowed.status_code == (201 if action == "feedback" else 200), allowed.text
    client.cookies.clear()

    ordinary = (await seeded_reviews.load(UUID(JOB_ID))).model_copy(update={"id": uuid4(), "review_set": None})
    await seeded_reviews.save(ordinary)
    familiar_write = await client.post(f"/enrich/{ordinary.id}/annotations/log/reject")
    assert familiar_write.status_code == 200
    assert (await client.get(f"{JOB_URL}/review-export")).status_code == 200


@pytest.mark.parametrize("action", ["confirm", "reject"])
async def test_stale_verdict_cannot_apply_to_swapped_primary(action, seeded_reviews, client):
    displayed = await get_tag(client)
    expected = review_precondition(displayed)
    swap = await client.post(f"{JOB_URL}/annotations/force/promote", json={**expected, "concept_index": 1})
    assert swap.status_code == 200
    stale = await client.post(f"{JOB_URL}/annotations/force/{action}", json=expected)
    assert stale.status_code == 409, stale.text
    force = next(row for row in (await client.get(f"{JOB_URL}/review-export")).json()["tags"] if row["tag_id"] == "force")
    assert force["reviewer_verdict"] == "swapped"
    assert force["final_concept_label"] == "Civil Rights Claim"


async def test_stale_swap_with_iri_less_backup_is_rejected(seeded_reviews, client):
    job = await seeded_reviews.load(UUID(JOB_ID))
    force = next(tag for tag in job.result.annotations if tag.id == "force")
    force.concepts[1].folio_iri = None
    await seeded_reviews.save(job)
    displayed = await get_tag(client)
    expected = review_precondition(displayed)
    current = await client.post(f"{JOB_URL}/annotations/force/promote", json={**expected, "concept_index": 2})
    assert current.status_code == 200
    stale = await client.post(f"{JOB_URL}/annotations/force/promote", json={
        **expected, "concept_index": 1, "expected_iri": None,
    })
    assert stale.status_code == 409, stale.text
    assert (await get_tag(client))["concepts"][0]["folio_label"] == "Police Misconduct"
    fresh = await client.post(f"{JOB_URL}/annotations/force/promote", json={
        **review_precondition(await get_tag(client)), "concept_index": 1,
    })
    assert fresh.status_code == 200
    assert fresh.json()["annotation"]["concepts"][0]["folio_iri"] is None


async def test_same_primary_concurrent_verdicts_require_current_revision(seeded_reviews, client):
    url = f"{JOB_URL}/annotations/force"
    expected = review_precondition(await get_tag(client))
    responses = await asyncio.gather(
        client.post(f"{url}/confirm", json=expected),
        client.post(f"{url}/reject", json=expected),
    )
    assert sorted(response.status_code for response in responses) == [200, 409]

    current = review_precondition(await get_tag(client))
    wrong_primary = {**current, "expected_primary": {**current["expected_primary"], "folio_label": "Other"}}
    assert (await client.post(f"{url}/confirm", json=wrong_primary)).status_code == 409
    for action, payload in (("confirm", None), ("reject", None), ("promote", {"concept_index": 1})):
        assert (await client.post(f"{url}/{action}", json=payload)).status_code == 409


@pytest.mark.parametrize("verdict", ["unreviewed", "swapped", "rejected"])
async def test_restore_review_set_does_not_confirm_a_dismissed_tag(verdict, seeded_reviews, client):
    job = await seeded_reviews.load(UUID(JOB_ID))
    force = next(tag for tag in job.result.annotations if tag.id == "force")
    force.state = "rejected"
    force.reviewer_verdict = verdict
    await seeded_reviews.save(job)

    restored = await client.post(f"{JOB_URL}/annotations/force/restore")
    assert restored.status_code == 200
    assert (await get_tag(client))["state"] == "confirmed"
    rows = (await client.get(f"{JOB_URL}/review-export")).json()["tags"]
    actual = next(row["reviewer_verdict"] for row in rows if row["tag_id"] == "force")
    assert actual == ("unreviewed" if verdict == "rejected" else verdict)


@pytest.mark.parametrize("action", ["bulk-reject", "cascade-promote"])
async def test_multi_tag_review_writes_invalidate_displayed_revision(action, seeded_reviews, client):
    displayed = await get_tag(client)
    iri = displayed["concepts"][0]["folio_iri"]
    if action == "bulk-reject":
        route = f"{JOB_URL}/annotations/bulk-reject"
        payload = {"folio_iri": iri}
    else:
        route = f"{JOB_URL}/cascade-promote"
        payload = {"old_iri": iri, "new_iri": displayed["concepts"][1]["folio_iri"]}
    response = await client.post(route, json=payload)
    assert response.status_code == 200
    assert response.json()["updated_count"] == 1
    assert (await get_tag(client))["review_revision"] == displayed.get("review_revision", 0) + 1
    stale = await client.post(f"{JOB_URL}/annotations/force/confirm", json=review_precondition(displayed))
    assert stale.status_code == 409
