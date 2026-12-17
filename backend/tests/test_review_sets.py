from __future__ import annotations

import json
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import UUID

from app import main
from app.api.routes import enrich
from app.models.job import Job
from app.storage.job_store import JobStore

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"
SET = FRONTEND / "review_sets" / "synthetic_force_claim.json"
JOB_ID = "14af55f4-cb11-4e64-9565-f0c9e6ba23fa"
JOB_URL = f"/enrich/{JOB_ID}"


def review_precondition(annotation):
    primary = annotation["concepts"][0]
    return {
        "review_revision": annotation.get("review_revision", 0),
        "expected_primary": {key: primary.get(key) for key in ("folio_iri", "folio_label", "concept_text")},
    }


@asynccontextmanager
async def _review_server(monkeypatch, store):
    from app.services import demo_seed

    monkeypatch.setattr(enrich, "_job_store", store)
    monkeypatch.setattr(main.app_settings, "jobs_dir", store.base_dir)
    monkeypatch.setattr(demo_seed, "seed_demo_jobs", AsyncMock())
    for name in ("_manage_ollama", "_index_folio_embeddings", "_warm_pipeline_caches_in_background",
                 "_stop_ollama", "_periodic_owl_update_check"):
        monkeypatch.setattr(main, name, AsyncMock())
    async with main.app.router.lifespan_context(main.app):
        yield


async def test_review_set_list_promotion_and_restart(tmp_path, monkeypatch, client):
    async with _review_server(monkeypatch, JobStore(tmp_path)):
        assert (await client.get("/review-sets")).json() == [
            {"job_id": JOB_ID, "title": "Excessive force excerpt (synthetic)"}
        ]
        job = (await client.get(JOB_URL)).json()
        force = next(a for a in job["result"]["annotations"] if a["id"] == "force")
        assert force["review_priority"] == 0
        assert force["concepts"][0]["confidence"] == 0.41
        assert [c["folio_label"] for c in force["concepts"][1:]] == [
            "Civil Rights Claim", "Police Misconduct"
        ]
        assert force["concepts"][1]["reason"] == "Captures the rights violation at a broader level."
        assert force["concepts"][1]["sources"] == ["Model A"]
        response = await client.post(
            f"{JOB_URL}/annotations/force/promote", json={**review_precondition(force), "concept_index": 1},
        )
        assert response.status_code == 200
        assert response.json()["annotation"]["concepts"][0]["folio_label"] == "Civil Rights Claim"
        assert response.json()["annotation"]["reviewer_verdict"] == "swapped"
        saved = (await client.get(JOB_URL)).json()

    async with _review_server(monkeypatch, JobStore(tmp_path)):
        assert (await client.get(JOB_URL)).json() == saved
        assert (await client.get("/review-sets")).json()[0]["job_id"] == JOB_ID


async def test_seeded_review_set_survives_cleanup(tmp_path):
    from app.services.review_sets import seed_review_sets

    store = JobStore(tmp_path)
    await seed_review_sets(store)
    legacy_job = Job.model_validate({
        **json.loads(SET.read_text())["cache"]["job"],
        "id": "14af55f4-cb11-4e64-9565-f0c9e6ba23fb",
    })
    await store.save(legacy_job)
    assert await store.cleanup_expired(retention_days=0) == 1
    assert await store.load(legacy_job.id) is None
    assert await store.load(UUID(JOB_ID)) is not None


def test_demo_job_without_review_fields_keeps_legacy_shape():
    job = Job.model_validate(json.loads((FRONTEND / "demos" / "rich_motion.json").read_text())["cache"]["job"])
    annotation = job.model_dump()["result"]["annotations"][0]
    assert "review_priority" not in annotation
    assert "reviewer_verdict" not in annotation
    assert "reason" not in annotation["concepts"][0]
    assert "sources" not in annotation["concepts"][0]
    assert "review_set" not in job.model_dump()


async def test_startup_skips_invalid_and_excessively_nested_review_sets(tmp_path, monkeypatch, client, caplog):
    from app.services import review_sets

    seeds = tmp_path / "seeds"
    seeds.mkdir()
    (seeds / "a-malformed.json").write_text("{")
    depth = 100_000
    (seeds / "b-nested.json").write_text("[" * depth + "0" + "]" * depth)
    (seeds / SET.name).write_text(SET.read_text())
    monkeypatch.setattr(review_sets, "REVIEW_SETS_DIR", seeds)
    monkeypatch.setattr(main.app_settings, "annotation_token", "synthetic-review-access")

    async with _review_server(monkeypatch, JobStore(tmp_path / "jobs")):
        assert (await client.get("/review-sets")).json()[0]["job_id"] == JOB_ID
        assert (await client.get(JOB_URL)).status_code == 200
        assert (await client.get(f"{JOB_URL}/review-export")).status_code == 200
    assert "a-malformed.json" in caplog.text
    assert "b-nested.json" in caplog.text


async def test_optional_review_seed_failure_leaves_startup_available(tmp_path, monkeypatch, client, caplog):
    from app.services import review_sets

    monkeypatch.setattr(review_sets, "seed_review_sets", AsyncMock(side_effect=OSError("seed directory unavailable")))
    async with _review_server(monkeypatch, JobStore(tmp_path)):
        assert (await client.get("/review-sets")).json() == []
    assert "seed directory unavailable" in caplog.text


async def test_seed_uuid_collision_logs_source_without_overwriting(tmp_path, monkeypatch, caplog):
    from app.services import review_sets

    seeds = tmp_path / "seeds"
    seeds.mkdir()
    monkeypatch.setattr(review_sets, "REVIEW_SETS_DIR", seeds)
    payload = json.loads(SET.read_text())
    (seeds / "a-first.json").write_text(json.dumps(payload))
    ordinary = Job.model_validate(payload["cache"]["job"])
    ordinary_store = JobStore(tmp_path / "ordinary")
    await ordinary_store.save(ordinary)
    snapshot = (await ordinary_store.load(ordinary.id)).model_dump_json()
    assert await review_sets.seed_review_sets(ordinary_store) == []
    assert (await ordinary_store.load(ordinary.id)).model_dump_json() == snapshot
    assert any("a-first.json" in msg and JOB_ID in msg for msg in caplog.messages)

    caplog.clear()
    store = JobStore(tmp_path / "review")
    catalog = await review_sets.seed_review_sets(store)
    first = (await store.load(ordinary.id)).model_dump_json()
    assert await review_sets.seed_review_sets(store) == catalog
    assert not caplog.messages

    # Same payload and UUID, with a different source identity.
    (seeds / "b-second.json").write_text(json.dumps(payload))
    assert await review_sets.seed_review_sets(store) == catalog
    assert (await store.load(ordinary.id)).model_dump_json() == first
    assert any("b-second.json" in msg and JOB_ID in msg for msg in caplog.messages)


async def test_seed_records_legacy_source_without_losing_review_verdict(tmp_path):
    from app.services.review_sets import seed_review_sets

    payload = json.loads(SET.read_text())
    legacy = Job.model_validate(payload["cache"]["job"])
    legacy.review_set = payload["title"]
    legacy.result.annotations[0].reviewer_verdict = "confirmed"
    store = JobStore(tmp_path)
    await store.save(legacy)

    assert await seed_review_sets(store) == [{"job_id": JOB_ID, "title": payload["title"]}]
    migrated = await store.load(legacy.id)
    assert migrated.review_set_source == SET.name
    assert migrated.result.annotations[0].reviewer_verdict == "confirmed"
