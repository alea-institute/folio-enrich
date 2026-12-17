import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest

from app.api.routes import enrich, export, feedback
from app.config import settings
from app.storage.feedback_store import FeedbackStore
from tests.test_review_sets import JOB_ID, JOB_URL, review_precondition


@pytest.fixture
async def seeded_reviews(monkeypatch, job_store, tmp_path, review_seed_dir):
    from app.services.review_sets import seed_review_sets

    monkeypatch.setattr(enrich, "_job_store", job_store)
    monkeypatch.setattr(export, "_job_store", job_store)
    monkeypatch.setattr(feedback, "_job_store", job_store)
    monkeypatch.setattr(feedback, "_feedback_store", FeedbackStore(tmp_path / "feedback"))
    monkeypatch.setattr(settings, "review_sets_enabled", True)
    for name in ("annotation_token", "admin_token", "cf_access_team_domain"):
        monkeypatch.setattr(settings, name, "")
    await seed_review_sets(job_store)
    return job_store


async def get_tag(client, tag_id="force"):
    job = (await client.get(JOB_URL)).json()
    return next(tag for tag in job["result"]["annotations"] if tag["id"] == tag_id)


@pytest.mark.parametrize("enabled", [True, False])
@pytest.mark.parametrize("action", [
    "confirm", "reject", "restore", "promote", "cascade-promote", "bulk-reject", "feedback",
    "post-job", "review/complete", "insights-push",
])
async def test_review_set_write_requires_scoped_access(action, enabled, seeded_reviews, client, monkeypatch):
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
    elif action in {"cascade-promote", "post-job", "review/complete", "insights-push"}:
        route = f"{JOB_URL}/{action}"
    elif action == "bulk-reject":
        route = f"{JOB_URL}/annotations/{action}"
    else:
        route = f"{JOB_URL}/annotations/force/{action}"
    method = "PATCH" if action == "post-job" else "POST"
    if action == "restore":
        assert (await client.post(f"{JOB_URL}/annotations/force/reject", json=review_precondition(tag))).status_code == 200
        payload = review_precondition(await get_tag(client))
    if action == "review/complete":
        assert (await client.patch(f"{JOB_URL}/post-job", json={"review_before_continuing": True})).status_code == 200
    if action == "insights-push":
        from app.models.job import PostJobState

        job = await seeded_reviews.load(UUID(JOB_ID))
        job.post_job = PostJobState(push="requested", push_status="failed")
        await seeded_reviews.save(job)
        push_result = enrich.insights_client.PushResult(state="not_configured", message="Synthetic push result.")
        monkeypatch.setattr(enrich.insights_client, "push_record", AsyncMock(return_value=push_result))

    monkeypatch.setattr(settings, "review_sets_enabled", enabled)
    monkeypatch.setattr(settings, "annotation_token", "synthetic-review-access")
    response = await client.get(JOB_URL)
    assert response.headers["Cache-Control"] == "private, no-store"
    before = response.json()
    assert before["review_capability"] == {"is_review_set": True, "enabled": enabled, "can_write": False}
    path = seeded_reviews.base_dir / f"{JOB_ID}.json"
    stored = path.read_bytes()
    if not enabled:
        for headers in ({}, {"X-Annotation-Token": "wrong"}, {"X-Annotation-Token": "synthetic-review-access"}):
            refused = await client.request(method, route, json=payload, headers=headers)
            assert refused.status_code == 409, refused.text
            assert refused.json() == {"detail": "Review sets are turned off"}
            assert (await client.get(JOB_URL, headers=headers)).json() == before
        assert (await client.get(JOB_URL)).json() == before
        assert path.read_bytes() == stored
        assert await feedback._feedback_store.list_all() == []
        return

    for headers in ({}, {"X-Annotation-Token": "wrong"}):
        refused = await client.request(method, route, json=payload, headers=headers)
        assert refused.status_code == 403, refused.text
    assert (await client.get(JOB_URL)).json() == before
    assert await feedback._feedback_store.list_all() == []

    client.cookies.set("folio_annotation_access", "synthetic-review-access")
    assert (await client.get(JOB_URL)).json()["review_capability"]["can_write"] is True
    cross_origin = await client.get(JOB_URL, headers={"Origin": "https://other.test"})
    assert cross_origin.json()["review_capability"]["can_write"] is False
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


@pytest.mark.parametrize("enabled", [True, False])
async def test_gold_session_changes_leave_imported_job_untouched(enabled, seeded_reviews, client, monkeypatch, tmp_path):
    from app.api.routes import gold
    from app.services.gold.store import GoldStore

    store = GoldStore(seeded_reviews, export_dir=tmp_path / "exports")
    monkeypatch.setattr(gold, "_gold_store", store)
    monkeypatch.setattr(settings, "review_sets_enabled", enabled)
    path = seeded_reviews.base_dir / f"{JOB_ID}.json"
    before = path.read_bytes()
    created = await client.post("/gold/sessions", json={"job_id": JOB_ID, "pre_selector": {"source": "lexicon-only"}})
    assert created.status_code == 201, created.text
    session = created.json()["session_id"]
    marked = await client.post(f"/gold/sessions/{session}/blind-segment", json={"start_char": 0, "end_char": 3})
    assert marked.status_code == 200, marked.text
    assert path.read_bytes() == before


@pytest.mark.parametrize("enabled", [True, False])
async def test_provider_probes_do_not_edit_imports(enabled, seeded_reviews, client, monkeypatch):
    from app.api.routes import settings as settings_routes

    provider = SimpleNamespace(model="synthetic", list_models=AsyncMock(return_value=[]), test_connection=AsyncMock())
    monkeypatch.setattr(settings_routes, "get_provider", lambda **kwargs: provider)
    monkeypatch.setattr(settings, "review_sets_enabled", enabled)
    path = seeded_reviews.base_dir / f"{JOB_ID}.json"
    before = path.read_bytes()
    payload = {"provider": "google", "api_key": "synthetic"}
    models = await client.post("/settings/models", json=payload)
    assert models.json() == {"models": [], "source": "dynamic"}
    connection = await client.post("/settings/test-connection", json=payload)
    assert connection.json()["success"] is True
    provider.list_models.assert_awaited_once()
    provider.test_connection.assert_awaited_once()
    assert path.read_bytes() == before


async def test_switch_preserves_confirmed_verdict_across_disable_and_reenable(seeded_reviews, client, monkeypatch):
    route = f"{JOB_URL}/annotations/force"
    confirmed = await client.post(f"{route}/confirm", json=review_precondition(await get_tag(client)))
    assert confirmed.status_code == 200, confirmed.text
    tag = confirmed.json()["annotation"]

    monkeypatch.setattr(settings, "review_sets_enabled", False)
    removed = await client.post(f"{route}/reject")
    assert removed.status_code == 409
    assert removed.json() == {"detail": "Review sets are turned off"}
    assert await get_tag(client) == tag
    assert (await client.get(f"{JOB_URL}/review-export")).status_code == 404

    monkeypatch.setattr(settings, "review_sets_enabled", True)
    assert await get_tag(client) == tag
    exported = await client.get(f"{JOB_URL}/review-export")
    assert exported.status_code == 200
    force = next(row for row in exported.json()["tags"] if row["tag_id"] == "force")
    assert force["reviewer_verdict"] == "confirmed"
    assert force["final_concept_iri"] == tag["concepts"][0]["folio_iri"]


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

    restored = await client.post(f"{JOB_URL}/annotations/force/restore", json=review_precondition(await get_tag(client)))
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


async def test_restore_refuses_missing_and_stale_displayed_primary(seeded_reviews, client):
    url = f"{JOB_URL}/annotations/force"
    first = review_precondition(await get_tag(client))
    assert (await client.post(f"{url}/reject", json=first)).status_code == 200
    dismissed = review_precondition(await get_tag(client))
    assert (await client.post(f"{url}/promote", json={**dismissed, "concept_index": 1})).status_code == 200
    assert (await client.post(f"{url}/reject", json=review_precondition(await get_tag(client)))).status_code == 200
    current = await get_tag(client)
    expected = review_precondition(current)
    wrong_primary = {**expected, "expected_primary": dismissed["expected_primary"]}
    for payload in (None, dismissed, wrong_primary):
        assert (await client.post(f"{url}/restore", json=payload)).status_code == 409
    assert await get_tag(client) == current
    assert (await client.post(f"{url}/restore", json=expected)).status_code == 200


@pytest.mark.parametrize(("enabled", "marked"), [(True, False), (False, False), (False, True)])
@pytest.mark.parametrize(("action", "kwargs", "status"), [
    ("promote", {"json": {"concept_index": "1", "expected_primary": "ignored", "review_revision": []}}, 200),
    ("promote", {"json": {"concept_index": 0, "other": True}}, 200),
    ("promote", {"json": ["legacy array"]}, 422),
    ("reject", {}, 200),
    ("reject", {"json": ["legacy array"]}, 200),
    ("reject", {"json": {"expected_primary": "ignored", "review_revision": []}}, 200),
    ("reject", {"content": "not JSON", "headers": {"Content-Type": "application/json"}}, 200),
])
async def test_ordinary_verdict_body_matches_origin_main(action, kwargs, status, seeded_reviews, client,
                                                         monkeypatch, enabled, marked):
    # Route signatures and responses at origin/main (0b87d1a2).
    job = await seeded_reviews.load(UUID(JOB_ID))
    ordinary = job.model_copy(update={"id": uuid4(), "review_set": job.review_set if marked else None})
    await seeded_reviews.save(ordinary)
    monkeypatch.setattr(settings, "review_sets_enabled", enabled)
    monkeypatch.setattr(settings, "annotation_token", "synthetic-review-access")
    response = await client.post(f"/enrich/{ordinary.id}/annotations/force/{action}", **kwargs)
    expected_status = 409 if marked and status != 422 else status
    assert response.status_code == expected_status, response.text
    if expected_status == 409:
        assert response.json() == {"detail": "Review sets are turned off"}
        assert (await seeded_reviews.load(ordinary.id)).model_dump() == ordinary.model_dump()
        return
    if status == 200:
        expected = "already_primary" if kwargs.get("json") == {"concept_index": 0, "other": True} else {
            "promote": "promoted", "reject": "rejected",
        }[action]
        assert response.json()["status"] == expected
        saved = await seeded_reviews.load(ordinary.id)
        assert next(tag for tag in saved.result.annotations if tag.id == "force").review_revision == 0


@pytest.mark.parametrize("marked", [False, True])
async def test_review_only_routes_unavailable_when_disabled(marked, seeded_reviews, client, monkeypatch):
    job = await seeded_reviews.load(UUID(JOB_ID))
    if not marked:
        job.review_set = None
        await seeded_reviews.save(job)
    monkeypatch.setattr(settings, "review_sets_enabled", False)
    monkeypatch.setattr(settings, "annotation_token", "synthetic-review-access")
    assert (await client.get(JOB_URL)).status_code == 200
    assert (await client.get(f"{JOB_URL}/export")).status_code == 200
    assert (await client.get(f"{JOB_URL}/post-job")).status_code == 200
    assert (await client.get(f"{JOB_URL}/annotations/force/lineage")).status_code == 200
    for route in ("/review-sets", f"{JOB_URL}/review-export", "/enrich/not-a-uuid/review-export"):
        response = await client.get(route)
        assert response.status_code == 404
        assert response.json() == {"detail": "Not Found"}
    for kwargs in ({}, {"json": ["invalid"]}, {"content": "{", "headers": {"Content-Type": "application/json"}}):
        response = await client.post(f"{JOB_URL}/annotations/force/confirm", **kwargs)
        assert response.status_code == 404
        assert response.json() == {"detail": "Not Found"}


@pytest.mark.parametrize("enabled", [True, False])
@pytest.mark.parametrize("bulk", [True, False])
async def test_review_feedback_deletion_respects_switch(enabled, bulk, seeded_reviews, client, monkeypatch):
    saved = await client.post("/feedback", json={"job_id": JOB_ID, "annotation_id": "force", "rating": "up"})
    assert saved.status_code == 201
    entry_id = saved.json()["id"]
    before = await feedback._feedback_store.list_all()
    monkeypatch.setattr(settings, "review_sets_enabled", enabled)
    monkeypatch.setattr(settings, "admin_token", "synthetic-admin-access")
    response = await client.delete(
        "/feedback" if bulk else f"/feedback/{entry_id}",
        headers={"X-Admin-Token": "synthetic-admin-access"},
    )
    if enabled:
        assert response.status_code == 200
        assert response.json() == {"deleted": 1}
        assert await feedback._feedback_store.list_all() == []
    else:
        assert response.status_code == 409
        assert response.json() == {"detail": "Review sets are turned off"}
        assert await feedback._feedback_store.list_all() == before


async def test_review_post_job_read_and_startup_do_not_persist_interrupted_push(seeded_reviews, client, monkeypatch):
    from app.models.job import PostJobState
    from app.services.post_job import flow

    job = await seeded_reviews.load(UUID(JOB_ID))
    job.post_job = PostJobState(push="requested", push_status="pending")
    await seeded_reviews.save(job)
    path = seeded_reviews.base_dir / f"{JOB_ID}.json"
    before = path.read_bytes()
    monkeypatch.setattr(settings, "annotation_token", "synthetic-review-access")

    await flow.recover_on_startup(seeded_reviews)
    assert path.read_bytes() == before
    url = f"{JOB_URL}/post-job"
    for headers in ({}, {"X-Annotation-Token": "synthetic-review-access"}):
        response = await client.get(url, headers=headers)
        assert response.status_code == 200
        assert response.json()["post_job"]["push_status"] == "failed"
        assert path.read_bytes() == before
    assert (await client.patch(url, json={})).status_code == 403
    assert path.read_bytes() == before
    response = await client.patch(url, json={}, headers={"X-Annotation-Token": "synthetic-review-access"})
    assert response.status_code == 200
    assert (await seeded_reviews.load(job.id)).post_job.push_status == "failed"


def _concurrent_review_process(base_dir, action, payload, entering, read_started, release, responses):
    """Serve a real verdict with an independent store and event loop."""
    from httpx import ASGITransport, AsyncClient

    from app.main import app
    from app.storage.job_store import JobStore

    settings.review_sets_enabled = True
    for setting in ("annotation_token", "admin_token", "cf_access_team_domain"):
        setattr(settings, setting, "")
    store = JobStore(base_dir)
    original_update = store.update
    original_read = store._read_job
    reads = 0

    def read(path):
        nonlocal reads
        job = original_read(path)
        reads += 1
        if reads == 2:  # First read authorizes, the second is inside the transaction.
            read_started.set()
            if release is not None and not release.wait(30):
                raise AssertionError("Timed out holding the transaction")
        return job

    async def update(*args):
        if entering is not None:
            entering.set()
        return await original_update(*args)

    store._read_job = read
    store.update = update
    enrich._job_store = store

    async def submit():
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            result = await client.post(f"{JOB_URL}/annotations/force/{action}", json=payload)
            responses.put((action, result.status_code))

    asyncio.run(submit())


async def test_overlapping_verdict_writes_are_atomic_across_processes(seeded_reviews, client):
    from multiprocessing import get_context

    displayed = review_precondition(await get_tag(client))
    context = get_context("spawn")
    first_read = context.Event()
    second_read = context.Event()
    second_entering = context.Event()
    release = context.Event()
    results = context.Queue()
    workers = [
        context.Process(target=_concurrent_review_process, args=(
            seeded_reviews.base_dir, action, displayed, entering, read, wait, results,
        )) for action, entering, read, wait in (
            ("confirm", None, first_read, release), ("reject", second_entering, second_read, None),
        )
    ]
    workers[0].start()
    try:
        assert first_read.wait(10)
        workers[1].start()
        assert second_entering.wait(15)
        blocked = not second_read.wait(0.5)
    finally:
        release.set()
        for worker in workers:
            if worker.pid is not None:
                worker.join(15)
                if worker.is_alive():
                    worker.terminate()
                    worker.join(5)
    assert [worker.exitcode for worker in workers] == [0, 0]
    assert blocked, "The second process read before the first process released its transaction"
    assert dict(results.get(timeout=2) for _ in workers) == {"confirm": 200, "reject": 409}
    saved = await get_tag(client)
    assert saved["review_revision"] == displayed["review_revision"] + 1
    assert saved["reviewer_verdict"] == "confirmed"
