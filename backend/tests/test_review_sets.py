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
        response = await client.post(f"{JOB_URL}/annotations/force/promote", json={"concept_index": 1})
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
