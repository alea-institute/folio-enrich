import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.api.routes import enrich, export, feedback
from app.config import settings
from app.models.annotation import Annotation, PropertyCandidate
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


LAYER_TAGS = {"properties": "claim-property", "individuals": "vale"}


async def get_layer_tag(client, layer):
    result = (await client.get(JOB_URL)).json()["result"]
    return next(tag for tag in result[layer] if tag["id"] == LAYER_TAGS[layer])


def layer_precondition(tag, layer):
    primary = tag if layer == "properties" else next(iter(tag["class_links"]), None)
    if tag.get("review_no_primary_class"):
        primary = None
    surface_field = "property_text" if layer == "properties" else "mention_text"
    return {
        "layer": layer,
        "review_revision": tag.get("review_revision", 0),
        "expected_primary": {
            "candidate_id": primary["candidate_id"] if primary is not None else tag["review_null_candidate_ids"]["0"],
            "folio_iri": primary["folio_iri"] if primary is not None else None,
            "folio_label": primary["folio_label"] if primary is not None else None,
            "concept_text": tag[surface_field],
            **({"annotation_id": (primary or {}).get("annotation_id")} if layer == "individuals" else {}),
        },
    }



def swap_target(tag, layer, index=1):
    if layer == "annotations":
        return tag["concepts"][index]["candidate_id"]
    if index:
        candidate = tag["alternates"][index - 1]
    elif layer == "properties":
        candidate = tag
    else:
        candidate = None if tag.get("review_no_primary_class") else next(iter(tag["class_links"]), None)
    return candidate["candidate_id"] if candidate is not None else tag["review_null_candidate_ids"][str(index)]


async def test_nested_property_swap_preserves_class_and_exports_original_candidates(seeded_reviews, client):
    class_url = f"{JOB_URL}/annotations/force"
    assert (await client.post(f"{class_url}/confirm", json=review_precondition(await get_tag(client)))).status_code == 200
    original_class = await get_tag(client)
    original = await get_layer_tag(client, "properties")
    assert original_class["span"]["start"] < original["span"]["start"]
    assert original_class["span"]["end"] == original["span"]["end"]
    response = await client.post(
        f"{JOB_URL}/properties/claim-property/swap",
        json={**layer_precondition(original, "properties"), "candidate_id": swap_target(original, "properties")},
    )
    assert response.status_code == 200, response.text
    swapped = await get_layer_tag(client, "properties")
    assert swapped == response.json()["annotation"]
    assert swapped["folio_label"] == "Asserted"
    assert swapped["folio_definition"] == "Expressed as a claim."
    assert swapped["reason"] == "Captures the asserting relation."
    assert swapped["sources"] == ["Model B"]
    assert swapped["alternates"] == [PropertyCandidate.model_validate(original).model_dump(mode="json")]
    assert await get_tag(client) == original_class

    exported = (await client.get(f"{JOB_URL}/review-export")).json()
    row = next(row for row in exported["tags"] if row["tag_id"] == original["id"])
    assert row["reviewer_verdict"] == "swapped"
    assert row["final_concept_label"] == "Asserted"
    assert row["final_concept_iri"] == original["alternates"][0]["folio_iri"]
    assert row["original_record"] == {"primary": swapped["alternates"][0], "backups": original["alternates"]}


async def test_individual_reject_restore_and_swap_export(seeded_reviews, client):
    layer = "individuals"
    original = await get_layer_tag(client, layer)
    route = f"{JOB_URL}/{layer}/vale"
    rejected = await client.post(f"{route}/reject", json=layer_precondition(original, layer))
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["annotation"]["reviewer_verdict"] == "rejected"
    dismissed = await get_layer_tag(client, layer)
    assert dismissed["state"] == "rejected"
    rejected_row = next(row for row in (await client.get(f"{JOB_URL}/review-export")).json()["tags"] if row["tag_id"] == "vale")
    assert rejected_row["reviewer_verdict"] == "rejected"
    assert rejected_row["final_concept_label"] == "Police Officer"
    restored = await client.post(f"{route}/restore", json=layer_precondition(dismissed, layer))
    assert restored.status_code == 200, restored.text
    restored_tag = restored.json()["annotation"]
    assert restored_tag.pop("review_revision") == 2
    assert restored_tag.get("reviewer_verdict", "unreviewed") == "unreviewed"
    assert restored_tag == original
    displayed = await get_layer_tag(client, layer)
    swapped = await client.post(f"{route}/swap", json={**layer_precondition(displayed, layer), "candidate_id": swap_target(displayed, layer)})
    assert swapped.status_code == 200, swapped.text
    updated = await get_layer_tag(client, layer)
    assert updated["class_links"][0]["folio_label"] == "Public Official"
    assert updated["alternates"][0]["folio_iri"] == original["class_links"][0]["folio_iri"]
    row = next(row for row in (await client.get(f"{JOB_URL}/review-export")).json()["tags"] if row["tag_id"] == "vale")
    assert row["reviewer_verdict"] == "swapped"
    assert row["final_concept_iri"] == original["alternates"][0]["folio_iri"]
    assert row["original_record"] == {"primary": updated["alternates"][0], "backups": original["alternates"]}


@pytest.mark.parametrize("layer", LAYER_TAGS)
@pytest.mark.parametrize("action", ["confirm", "reject", "swap", "restore"])
async def test_layer_verdict_requires_access_and_current_primary_and_revision(
    layer, action, seeded_reviews, client, monkeypatch,
):
    route = f"{JOB_URL}/{layer}/{LAYER_TAGS[layer]}"
    original = await get_layer_tag(client, layer)
    stale = {**layer_precondition(original, layer), "candidate_id": swap_target(original, layer)}
    monkeypatch.setattr(settings, "annotation_token", "synthetic-review-access")
    assert (await client.post(f"{route}/{action}", json=stale)).status_code == 403
    headers = {"X-Annotation-Token": "synthetic-review-access"}
    first = "reject" if action == "restore" else "confirm"
    assert (await client.post(f"{route}/{first}", json=stale, headers=headers)).status_code == 200
    current = await get_layer_tag(client, layer)
    valid = {**layer_precondition(current, layer), "candidate_id": swap_target(current, layer)}
    invalid_primary = {**valid, "expected_primary": {**valid["expected_primary"], "folio_label": "Other"}}
    before = (seeded_reviews.base_dir / f"{JOB_ID}.json").read_bytes()
    for payload in (None, stale, invalid_primary):
        response = await client.post(f"{route}/{action}", json=payload, headers=headers)
        assert response.status_code == 409, response.text
    assert (seeded_reviews.base_dir / f"{JOB_ID}.json").read_bytes() == before
    assert (await client.post(f"{route}/{action}", json=valid, headers=headers)).status_code == 200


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
        "promote": {**review_precondition(tag), "concept_index": 1, "candidate_id": swap_target(tag, "annotations")},
        "cascade-promote": {"old_iri": iri, "new_iri": next_iri, "expected_tags": {"force": {
            **review_precondition(tag), "candidate_id": swap_target(tag, "annotations"),
        }}},
        "bulk-reject": {"folio_iri": iri, "expected_tags": {"force": review_precondition(tag)}},
        "feedback": {"job_id": JOB_ID, "annotation_id": "force", "rating": "up", **review_precondition(tag)},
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
            assert refused.status_code == (404 if action == "confirm" else 409), refused.text
            assert refused.json() == {"detail": "Not Found" if action == "confirm" else "Review sets are turned off"}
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
    swap = await client.post(f"{JOB_URL}/annotations/force/promote", json={**expected, "concept_index": 1, "candidate_id": swap_target(displayed, "annotations")})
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
    current = await client.post(f"{JOB_URL}/annotations/force/promote", json={**expected, "concept_index": 2, "candidate_id": swap_target(displayed, "annotations", 2)})
    assert current.status_code == 200
    stale = await client.post(f"{JOB_URL}/annotations/force/promote", json={
        **expected, "concept_index": 1, "candidate_id": swap_target(displayed, "annotations"), "expected_iri": None,
    })
    assert stale.status_code == 409, stale.text
    assert (await get_tag(client))["concepts"][0]["folio_label"] == "Police Misconduct"
    fresh = await client.post(f"{JOB_URL}/annotations/force/promote", json={
        **review_precondition(await get_tag(client)), "concept_index": 1, "candidate_id": swap_target(displayed, "annotations"),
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
    payload["expected_tags"] = {"force": review_precondition(displayed)}
    if action == "cascade-promote":
        payload["expected_tags"]["force"]["candidate_id"] = swap_target(displayed, "annotations")
    response = await client.post(route, json=payload)
    assert response.status_code == 200
    assert response.json()["updated_count"] == 1
    assert (await get_tag(client))["review_revision"] == displayed.get("review_revision", 0) + 1
    stale = await client.post(f"{JOB_URL}/annotations/force/confirm", json=review_precondition(displayed))
    assert stale.status_code == 409


@pytest.mark.parametrize("action", ["bulk-reject", "cascade-promote"])
async def test_stale_batch_writes_change_no_tags(action, seeded_reviews, client):
    def add_peer(job):
        force = next(tag for tag in job.result.annotations if tag.id == "force")
        job.result.annotations.insert(0, force.model_copy(deep=True, update={"id": "peer"}))
        return True

    await seeded_reviews.update(UUID(JOB_ID), add_peer)
    force, peer = await get_tag(client), await get_tag(client, "peer")
    stale = {"peer": review_precondition(peer), "force": review_precondition(force)}
    iri = force["concepts"][0]["folio_iri"]
    if action == "bulk-reject":
        route, payload = f"{JOB_URL}/annotations/bulk-reject", {"folio_iri": iri}
    else:
        route, payload = f"{JOB_URL}/cascade-promote", {
            "old_iri": iri, "new_iri": force["concepts"][1]["folio_iri"],
        }
    if action == "cascade-promote":
        for tag in (force, peer):
            stale[tag["id"]]["candidate_id"] = swap_target(tag, "annotations")
    assert (await client.post(f"{JOB_URL}/annotations/force/confirm", json=stale["force"])).status_code == 200
    path = seeded_reviews.base_dir / f"{JOB_ID}.json"
    before = path.read_bytes()
    current_force = review_precondition(await get_tag(client))
    if action == "cascade-promote":
        current_force["candidate_id"] = stale["force"]["candidate_id"]
    for expected in (None, stale, {"peer": stale["peer"]}, {**stale, "force": {
        **current_force, "expected_primary": {**current_force["expected_primary"], "concept_text": "Other"},
    }}):
        response = await client.post(route, json={**payload, "expected_tags": expected})
        assert response.status_code == 409, response.text
        assert path.read_bytes() == before
        assert await feedback._feedback_store.list_all() == []
    fresh = await client.post(route, json={**payload, "expected_tags": {**stale, "force": current_force}})
    assert fresh.status_code == 200, fresh.text
    assert fresh.json()["updated_count"] == 2


async def test_restore_refuses_missing_and_stale_displayed_primary(seeded_reviews, client):
    url = f"{JOB_URL}/annotations/force"
    first = review_precondition(await get_tag(client))
    assert (await client.post(f"{url}/reject", json=first)).status_code == 200
    displayed = await get_tag(client)
    dismissed = review_precondition(displayed)
    assert (await client.post(f"{url}/promote", json={
        **dismissed, "concept_index": 1, "candidate_id": swap_target(displayed, "annotations"),
    })).status_code == 200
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


async def test_disabled_review_routes_match_unknown_routes_for_schema_and_methods(seeded_reviews, client, monkeypatch):
    enabled = (await client.get("/openapi.json")).json()["paths"]
    review_paths = {
        "/review-sets": "/review-sets",
        "/enrich/{job_id}/review-export": f"{JOB_URL}/review-export",
        "/enrich/{job_id}/feedback": f"{JOB_URL}/feedback",
        "/enrich/{job_id}/annotations/{annotation_id}/confirm": f"{JOB_URL}/annotations/force/confirm",
        "/enrich/{job_id}/annotations/{annotation_id}/swap": f"{JOB_URL}/annotations/force/swap",
    }
    for layer, tag_id in LAYER_TAGS.items():
        for action in ("confirm", "reject", "restore", "swap"):
            review_paths[f"/enrich/{{job_id}}/{layer}/{{tag_id}}/{action}"] = f"{JOB_URL}/{layer}/{tag_id}/{action}"
    assert review_paths.keys() <= enabled.keys()

    monkeypatch.setattr(settings, "review_sets_enabled", False)
    disabled = (await client.get("/openapi.json")).json()["paths"]
    assert set(enabled) - set(disabled) == review_paths.keys()
    assert (await client.get(JOB_URL)).json()["review_capability"]["can_write"] is False
    path = seeded_reviews.base_dir / f"{JOB_ID}.json"
    before = path.read_bytes()
    for route in review_paths.values():
        for suffix in ("", "/"):
            for method in ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE"):
                response = await client.request(method, route + suffix)
                assert response.status_code == 404, (method, route, response.text)
                assert "Allow" not in response.headers and "Location" not in response.headers
                if method != "HEAD":
                    assert response.json() == {"detail": "Not Found"}
    for origin in ("http://localhost:3000", "https://different.example"):
        for method, extra in (
            ("GET", {}),
            ("POST", {}),
            ("OPTIONS", {"Access-Control-Request-Method": "POST",
                         "Access-Control-Request-Headers": "Content-Type, X-Annotation-Token"}),
        ):
            headers = {"Origin": origin, **extra}
            unknown = await client.request(method, "/unknown-review-route", headers=headers)
            assert unknown.status_code == (200 if method == "OPTIONS" else 404)
            assert "access-control-allow-origin" in unknown.headers
            for route in review_paths.values():
                response = await client.request(method, route, headers=headers)
                assert (response.status_code, response.content, dict(response.headers)) == (
                    unknown.status_code, unknown.content, dict(unknown.headers),
                )
    assert path.read_bytes() == before
    assert await feedback._feedback_store.list_all() == []
    monkeypatch.setattr(settings, "review_sets_enabled", True)
    assert (await client.get("/openapi.json")).json()["paths"] == enabled


async def test_review_feedback_accepts_real_scoped_cookie_and_rejects_stale_side_effects(
    seeded_reviews, monkeypatch,
):
    monkeypatch.setattr(settings, "annotation_token", "synthetic-review-access")
    path = seeded_reviews.base_dir / f"{JOB_ID}.json"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="https://test") as client:
        assert not (await client.get(JOB_URL)).json()["review_capability"]["can_write"]
        auth = await client.post("/gold/access", json={"token": "synthetic-review-access"})
        assert auth.status_code == 200
        assert {cookie.path for cookie in client.cookies.jar} == {"/gold", "/enrich"}
        assert all(cookie.secure for cookie in client.cookies.jar)
        assert (await client.get(JOB_URL)).json()["review_capability"]["can_write"]

        tag = await get_tag(client)
        payload = {"annotation_id": "force", "rating": "up", "comment": "Current", **review_precondition(tag)}
        route = f"{JOB_URL}/feedback"
        assert (await client.post("/feedback", json={**payload, "job_id": JOB_ID})).status_code == 403
        saved = await client.post(route, json=payload, headers={"Origin": "https://test"})
        assert saved.status_code == 201, saved.text
        current = await get_tag(client)
        assert saved.json()["annotation"] == current
        assert current["review_revision"] == 1
        assert current["feedback"][0]["comment"] == "Current"
        assert current["feedback"][0]["review_revision"] == payload["review_revision"]
        assert current["feedback"][0]["review_primary"] == {**payload["expected_primary"], "annotation_id": None}
        stored = path.read_bytes()
        entries = await feedback._feedback_store.list_all()
        assert len(entries) == 1
        assert entries[0].id == saved.json()["id"]
        wrong_primary = {**review_precondition(current), "expected_primary": {
            **payload["expected_primary"], "folio_iri": "https://example.org/other",
        }}
        for expected in ({}, review_precondition(tag), wrong_primary):
            stale = await client.post(route, json={
                "annotation_id": "force", "rating": "down", "comment": "Stale", **expected,
            }, headers={"Origin": "https://test"})
            assert stale.status_code == 409, stale.text
            assert path.read_bytes() == stored
            assert await feedback._feedback_store.list_all() == entries

        edited = await client.post(route, json={
            "annotation_id": "force", "rating": "down", "comment": "", **review_precondition(current),
        }, headers={"Origin": "https://test"})
        assert edited.status_code == 201, edited.text
        assert edited.json()["id"] == saved.json()["id"]
        current = await get_tag(client)
        assert current["review_revision"] == 2
        assert current["feedback"][0]["rating"] == "down"
        assert current["feedback"][0]["comment"] == ""

        assert (await client.delete("/gold/access")).status_code == 204
        logged_out = {**payload, **review_precondition(current)}
        assert (await client.post(route, json=logged_out, headers={"Origin": "https://test"})).status_code == 403


@pytest.mark.parametrize("enabled", [True, False])
@pytest.mark.parametrize("bulk", [True, False])
async def test_review_feedback_deletion_respects_switch(enabled, bulk, seeded_reviews, client, monkeypatch):
    saved = await client.post("/feedback", json={
        "job_id": JOB_ID, "annotation_id": "force", "rating": "up", **review_precondition(await get_tag(client)),
    })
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


async def test_legacy_class_revision_and_missing_feedback_response_bytes(client, job_store, monkeypatch):
    # Captured using the annotation and feedback declarations at origin/main (2116502).
    from tests.helpers import make_job

    monkeypatch.setattr(enrich, "_job_store", job_store)
    tag = Annotation(id="legacy", span={"start": 0, "end": 1, "text": "x"}, review_revision=3)
    job = make_job(text="x")
    job.result.annotations = [tag]
    await job_store.save(job)

    expected_tag = (
        b'{"id":"legacy","span":{"start":0,"end":1,"text":"x","sentence_text":null},'
        b'"concepts":[],"state":"preliminary","dismissed_at":null,"lineage":[],"feedback":[],"review_revision":3}'
    )
    persisted = json.loads((job_store.base_dir / f"{job.id}.json").read_bytes())
    assert json.dumps(persisted["result"]["annotations"][0], separators=(",", ":")).encode() == expected_tag
    legacy = await client.get(f"/enrich/{job.id}")
    assert legacy.status_code == 200
    assert expected_tag in legacy.content

    response = await client.post("/feedback", json={})
    assert response.status_code == 422
    assert response.content == (
        b'{"detail":[{"type":"missing","loc":["body","job_id"],"msg":"Field required","input":{}},'
        b'{"type":"missing","loc":["body","annotation_id"],"msg":"Field required","input":{}},'
        b'{"type":"missing","loc":["body","rating"],"msg":"Field required","input":{}}]}'
    )


async def test_stored_duplicate_id_review_writes_stay_in_their_layer(seeded_reviews, client):
    job = await seeded_reviews.load(UUID(JOB_ID))
    job.result.properties[0].id = "force"
    await seeded_reviews.save(job)
    class_before = await get_tag(client)
    prop = (await client.get(JOB_URL)).json()["result"]["properties"][0]
    response = await client.post(f"{JOB_URL}/properties/force/confirm", json=layer_precondition(prop, "properties"))
    assert response.status_code == 200
    assert response.json()["annotation"]["reviewer_verdict"] == "confirmed"
    assert await get_tag(client) == class_before

    for endpoint in (f"{JOB_URL}/feedback", "/feedback"):
        wrong_layer = {"job_id": JOB_ID, "annotation_id": "force", "rating": "up",
                       **review_precondition(class_before), "layer": "properties"}
        assert (await client.post(endpoint, json=wrong_layer)).status_code == 409
        assert await get_tag(client) == class_before
        assert await feedback._feedback_store.list_all() == []


@pytest.mark.parametrize("target", ["class", "property", "individual", "feedback"])
async def test_review_revision_stops_at_js_safe_integer_without_side_effects(target, seeded_reviews, client):
    job = await seeded_reviews.load(UUID(JOB_ID))
    layer = {"class": "annotations", "property": "properties", "individual": "individuals",
             "feedback": "annotations"}[target]
    tags = getattr(job.result, layer)
    tag = next(t for t in tags if t.id == LAYER_TAGS.get(layer, "force"))
    tag.review_revision = 2**53 - 2
    await seeded_reviews.save(job)
    route = f"{JOB_URL}/{layer}/{tag.id}/confirm" if target != "feedback" else f"{JOB_URL}/feedback"

    def payload(data):
        if layer != "annotations":
            return layer_precondition(data, layer)
        expected = review_precondition(data)
        return {**expected, "annotation_id": tag.id, "rating": "up"} if target == "feedback" else expected

    response = await client.post(route, json=payload(tag.model_dump(mode="json")))
    assert response.status_code == (201 if target == "feedback" else 200)
    updated = response.json()["annotation"]
    assert updated["review_revision"] == 2**53 - 1
    stored = (seeded_reviews.base_dir / f"{JOB_ID}.json").read_bytes()
    feedback_before = await feedback._feedback_store.list_all()
    response = await client.post(route, json=payload(updated))
    assert response.status_code == 409
    assert (seeded_reviews.base_dir / f"{JOB_ID}.json").read_bytes() == stored
    assert await feedback._feedback_store.list_all() == feedback_before


async def test_review_feedback_tracks_same_surface_candidates_separately(seeded_reviews, client):
    def copy_primary(job):
        tag = next(item for item in job.result.annotations if item.id == "force")
        alternate = tag.concepts[1]
        tag.concepts[1] = tag.concepts[0].model_copy(update={
            "candidate_id": alternate.candidate_id, "reason": alternate.reason, "sources": alternate.sources,
        })
        return True

    await seeded_reviews.update(UUID(JOB_ID), copy_primary)
    primary = await get_tag(client)

    async def rate(displayed, comment):
        return await client.post(f"{JOB_URL}/feedback", json={
            "annotation_id": "force", "rating": "up", "comment": comment, **review_precondition(displayed),
        })

    first = await rate(primary, "Primary note")
    assert first.status_code == 201
    rated = first.json()["annotation"]
    swapped = await client.post(f"{JOB_URL}/annotations/force/swap", json={
        **review_precondition(rated), "candidate_id": swap_target(primary, "annotations"),
    })
    assert swapped.status_code == 200
    alternate = swapped.json()["annotation"]
    wrong = {**rated, "review_revision": alternate["review_revision"]}
    assert (await rate(wrong, "Stale candidate")).status_code == 409
    second = await rate(alternate, "Alternate note")
    assert second.status_code == 201
    assert first.json()["id"] != second.json()["id"]
    expected = {
        primary["concepts"][0]["candidate_id"]: "Primary note",
        alternate["concepts"][0]["candidate_id"]: "Alternate note",
    }
    assert {item["review_primary"]["candidate_id"]: item["comment"]
            for item in second.json()["annotation"]["feedback"]} == expected
    entries = await feedback._feedback_store.list_all()
    assert {entry.candidate_id: entry.comment for entry in entries} == expected


async def test_candidate_note_blur_is_independent_of_verdicts_and_restore_preserves_notes(seeded_reviews, client):
    route = f"{JOB_URL}/annotations/force"
    feedback_route = f"{JOB_URL}/feedback"

    async def save_feedback(tag, comment, *, note_only=False, omit_revision=False):
        expected = review_precondition(tag)
        if omit_revision:
            del expected["review_revision"]
        response = await client.post(feedback_route, json={
            "annotation_id": "force", "rating": "up", "comment": comment, "note_only": note_only, **expected,
        })
        assert response.status_code == 201, response.text
        return response.json()["annotation"]

    async def verdict(tag, action, **extra):
        response = await client.post(f"{route}/{action}", json={**review_precondition(tag), **extra})
        assert response.status_code == 200, response.text
        return response.json()["annotation"]

    rated = await save_feedback(await get_tag(client), "Original note")
    edited = await save_feedback(rated, "Blur before confirm", note_only=True, omit_revision=True)
    assert edited["review_revision"] == rated["review_revision"]
    confirmed = await verdict(rated, "confirm")
    assert confirmed["feedback"][0]["comment"] == "Blur before confirm"

    swapped = await verdict(confirmed, "swap", candidate_id=swap_target(confirmed, "annotations"))
    edited = await save_feedback(rated, "Blur after swap", note_only=True)
    assert edited["review_revision"] == swapped["review_revision"]
    old_id = rated["concepts"][0]["candidate_id"]
    new_id = swapped["concepts"][0]["candidate_id"]
    assert edited["feedback"][0]["review_primary"]["candidate_id"] == old_id
    assert edited["concepts"][0]["candidate_id"] == new_id

    alternate = await save_feedback(swapped, "Alternate note")
    restored = await verdict(await verdict(alternate, "reject"), "restore")
    expected = {old_id: "Blur after swap", new_id: "Alternate note"}
    assert {item["review_primary"]["candidate_id"]: item["comment"] for item in restored["feedback"]} == expected
    assert {entry.candidate_id: entry.comment for entry in await feedback._feedback_store.list_all()} == expected

async def test_rated_note_rebuilds_external_feedback_after_admin_clear(seeded_reviews, client, monkeypatch):
    monkeypatch.setattr(settings, "admin_token", "test-admin")
    client.headers["X-Annotation-Token"] = "test-admin"
    tag = await get_tag(client)
    payload = {"annotation_id": "force", "rating": "up", **review_precondition(tag)}
    rated = await client.post(f"{JOB_URL}/feedback", json={**payload, "comment": "Before clear"})
    assert rated.status_code == 201
    cleared = await client.delete("/feedback", headers={"X-Admin-Token": "test-admin"})
    assert cleared.status_code == 200, cleared.text
    assert cleared.json() == {"deleted": 1}
    assert await feedback._feedback_store.list_all() == []

    saved = await client.post(f"{JOB_URL}/feedback", json={
        **payload, "note_only": True, "comment": "After clear",
    })
    assert saved.status_code == 201, saved.text
    [item] = (await get_tag(client))["feedback"]
    [entry] = await feedback._feedback_store.list_all()
    assert (item["id"], item["rating"], item["comment"]) == (saved.json()["id"], entry.rating, entry.comment)
    assert item["id"] == entry.id
    assert (entry.rating, entry.comment) == ("up", "After clear")


async def test_unrated_note_can_be_saved_and_later_rated(seeded_reviews, client):
    payload = {"annotation_id": "force", **review_precondition(await get_tag(client))}
    saved = await client.post(f"{JOB_URL}/feedback", json={
        **payload, "note_only": True, "comment": "Standalone note",
    })
    assert saved.status_code == 201, saved.text
    [item] = (await get_tag(client))["feedback"]
    assert item["comment"] == "Standalone note"
    assert item["rating"] == "note"
    assert await feedback._feedback_store.list_all() == []

    rated = await client.post(f"{JOB_URL}/feedback", json={**payload, "rating": "up"})
    assert rated.status_code == 201, rated.text
    [item] = (await get_tag(client))["feedback"]
    assert item["rating"] == "up"
    assert item["comment"] == "Standalone note"
    assert item["id"] == rated.json()["id"]


async def test_no_class_swap_exports_individual_without_a_class(seeded_reviews, client):
    def add_candidates(job):
        individual = next(tag for tag in job.result.individuals if tag.id == "vale")
        individual.class_links.append(individual.primary_class_link.model_copy(update={
            "candidate_id": "synthetic-secondary", "folio_label": "Secondary class",
            "folio_iri": "https://example.org/synthetic-secondary",
        }))
        individual.alternates.append(None)
        individual.review_null_candidate_ids[len(individual.alternates)] = "synthetic-no-class"
        return True

    await seeded_reviews.update(UUID(JOB_ID), add_candidates)
    prior = await get_layer_tag(client, "individuals")
    swapped = await client.post(f"{JOB_URL}/individuals/vale/swap", json={
        **layer_precondition(prior, "individuals"), "candidate_id": "synthetic-no-class",
    })
    assert swapped.status_code == 200, swapped.text
    individual = swapped.json()["annotation"]
    assert individual["review_no_primary_class"]
    assert individual["class_links"] == prior["class_links"][1:]

    html = await client.get(f"{JOB_URL}/export?format=html")
    assert html.status_code == 200
    assert f'title="{individual["name"]} ({individual["individual_type"]})"' in html.text
    assert "Secondary class" not in html.text

    brat = await client.get(f"{JOB_URL}/export?format=brat")
    assert brat.status_code == 200
    row = next(line for line in brat.text.splitlines() if line.endswith("\t" + individual["mention_text"]))
    tag_ref, label, *_ = row.split()
    assert label == individual["individual_type"].upper()
    assert not any(f"FOLIO_IRI {tag_ref} " in line for line in brat.text.splitlines())
