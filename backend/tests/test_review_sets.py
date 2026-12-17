from __future__ import annotations

import json
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import UUID
import pytest

from app import main
from app.api.routes import enrich, export
from app.models.job import Job
from app.storage.job_store import JobStore

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"
SET = Path(__file__).resolve().parent / "fixtures" / "review_sets" / "synthetic_force_claim.json"
JOB_ID = "14af55f4-cb11-4e64-9565-f0c9e6ba23fa"
JOB_URL = f"/enrich/{JOB_ID}"
pytestmark = pytest.mark.usefixtures("review_seed_dir")


def review_precondition(annotation):
    primary = annotation["concepts"][0]
    return {
        "review_revision": annotation.get("review_revision", 0),
        "expected_primary": {key: primary.get(key) for key in ("candidate_id", "folio_iri", "folio_label", "concept_text")},
    }


@asynccontextmanager
async def _review_server(monkeypatch, store, *, enabled=True):
    from app.services import demo_seed

    monkeypatch.setattr(enrich, "_job_store", store)
    monkeypatch.setattr(main.app_settings, "jobs_dir", store.base_dir)
    if enabled:
        monkeypatch.setenv("FOLIO_ENRICH_REVIEW_SETS_ENABLED", "true")
    else:
        monkeypatch.delenv("FOLIO_ENRICH_REVIEW_SETS_ENABLED", raising=False)
    monkeypatch.setattr(main.app_settings, "review_sets_enabled", type(main.app_settings)().review_sets_enabled)
    seed_demos = AsyncMock()
    monkeypatch.setattr(demo_seed, "seed_demo_jobs", seed_demos)
    for name in ("_manage_ollama", "_index_folio_embeddings", "_warm_pipeline_caches_in_background",
                 "_stop_ollama", "_periodic_owl_update_check"):
        monkeypatch.setattr(main, name, AsyncMock())
    async with main.app.router.lifespan_context(main.app):
        yield seed_demos


async def test_review_sets_default_off_skips_seeding_and_leaves_demo_startup(tmp_path, monkeypatch, client):
    store = JobStore(tmp_path)
    async with _review_server(monkeypatch, store, enabled=False) as seed_demos:
        catalog = await client.get("/review-sets")
        assert catalog.status_code == 404
        assert catalog.json() == {"detail": "Not Found"}
        assert "X-Review-Sets-Enabled" not in catalog.headers
        assert await store.load(UUID(JOB_ID)) is None
        assert (await client.get(JOB_URL)).status_code == 404
        seed_demos.assert_awaited_once()


async def test_review_set_list_promotion_and_restart(tmp_path, monkeypatch, client):
    async with _review_server(monkeypatch, JobStore(tmp_path)):
        catalog = await client.get("/review-sets")
        assert "X-Review-Sets-Enabled" not in catalog.headers
        assert catalog.json() == [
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
            f"{JOB_URL}/annotations/force/promote", json={**review_precondition(force), "concept_index": 1, "candidate_id": force["concepts"][1]["candidate_id"]},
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


async def test_demo_job_without_review_fields_keeps_legacy_shape(monkeypatch, job_store, client):
    job = Job.model_validate(json.loads((FRONTEND / "demos" / "rich_motion.json").read_text())["cache"]["job"])
    annotation = job.model_dump()["result"]["annotations"][0]
    assert "review_priority" not in annotation
    assert "reviewer_verdict" not in annotation
    assert "reason" not in annotation["concepts"][0]
    assert "sources" not in annotation["concepts"][0]
    assert "review_set" not in job.model_dump()
    assert "review_capability" not in job.model_dump()
    result = job.model_dump()["result"]
    for layer in ("properties", "individuals"):
        assert result[layer]
        for tag in result[layer]:
            assert not {
                "alternates", "reason", "sources", "review_priority", "reviewer_verdict", "state",
                "review_revision", "review_original_candidates", "review_state_before_reject",
            }.intersection(tag)
    monkeypatch.setattr(enrich, "_job_store", job_store)
    monkeypatch.setattr(export, "_job_store", job_store)
    monkeypatch.setattr(main.app_settings, "review_sets_enabled", False)
    await job_store.save(job)
    headers = {"Origin": "https://example.test"}
    ordinary = await client.get(f"/enrich/{job.id}", headers=headers)
    assert ordinary.json() == json.loads(job.model_dump_json())
    demo = await client.get("/static/demos/rich_motion.json", headers=headers)
    unavailable = await client.get(f"/static/review_sets/{SET.name}", headers=headers)
    assert ordinary.status_code == demo.status_code == 200
    assert unavailable.status_code == 404
    assert {path.name for path in (FRONTEND / "review_sets").iterdir()} == {"README.md"}
    for response in (ordinary, demo):
        assert "X-Review-Sets-Enabled" not in response.headers
        assert "X-Review-Sets-Enabled" not in response.headers.get("Access-Control-Expose-Headers", "")
    response = await client.get(f"/enrich/{job.id}/export")
    assert response.status_code == 200
    exported = response.json()
    assert [tag["id"] for tag in exported["properties"]] == [tag["id"] for tag in result["properties"]]
    assert [tag["id"] for tag in exported["individuals"]] == [tag["id"] for tag in result["individuals"]]


async def test_startup_skips_invalid_and_excessively_nested_review_sets(tmp_path, monkeypatch, client, caplog):
    seeds = tmp_path / "seeds"
    seeds.mkdir()
    (seeds / "a-malformed.json").write_text("{")
    depth = 100_000
    (seeds / "b-nested.json").write_text("[" * depth + "0" + "]" * depth)
    (seeds / SET.name).write_text(SET.read_text())
    monkeypatch.setattr(main.app_settings, "review_sets_dir", seeds)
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
    monkeypatch.setattr(main.app_settings, "review_sets_dir", seeds)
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


@pytest.mark.parametrize(("field", "value"), [
    ("annotations.0.id", ""),
    ("annotations.0.id", "."),
    ("annotations.0.id", "section/force"),
    ("annotations.0.id", "x" * 129),
    ("properties.0.id", "force"),
    ("individuals.0.id", "force"),
    ("annotations.1.concepts.0.id", "force"),
    ("annotations.0.concepts.0.confidence", "NaN"),
    ("annotations.0.concepts.0.confidence", "Infinity"),
    ("annotations.0.concepts.0.confidence", float("-inf")),
    ("annotations.0.concepts.0.confidence", 1.01),
    ("properties.0.confidence", -0.01),
    ("individuals.0.class_links.0.confidence", "NaN"),
    ("properties.0.alternates.0.id", "force"),
    ("individuals.0.alternates.0.id", "unsafe/id"),
    ("properties.0.alternates.0.confidence", "NaN"),
    ("individuals.0.alternates.0.score", "Infinity"),
    ("properties.0.alternates.0.branch_color", "red"),
    ("individuals.0.alternates.0.color", "#broken"),
    ("properties.0.review_revision", -1),
    ("properties.0.review_revision", 9007199254740993),
    ("individuals.0.review_revision", "1"),
    ("annotations.0.review_revision", 1.0),
    ("properties.0.state", "unsupported"),
    ("individuals.0.review_state_before_reject", "backup"),
    ("individuals.0.reviewer_verdict", "unsupported"),
    ("annotations.0.lineage.0.confidence", "Infinity"),
    ("annotations.0.concepts.0.branch_color", '#123456" data-review-probe="'),
    ("metadata.preliminary.0.color", "red"),
])
async def test_seed_skips_first_invalid_field_beside_valid_job(tmp_path, monkeypatch, caplog, field, value):
    from app.services import review_sets

    seeds = tmp_path / "seeds"
    seeds.mkdir()
    monkeypatch.setattr(main.app_settings, "review_sets_dir", seeds)
    seed = json.loads(SET.read_text())
    (seeds / SET.name).write_text(json.dumps(seed))
    record = seed["cache"]["job"]
    invalid_id = UUID(int=1)
    record["id"] = str(invalid_id)
    result = record["result"]
    result["metadata"] = {"preliminary": [{}]}
    result["annotations"][0]["lineage"] = [{"stage": "entity_ruler", "action": "created"}]
    target = result
    *parents, key = field.split(".")
    for part in parents:
        target = target[int(part) if part.isdigit() else part]
    target[key] = value
    (seeds / "invalid.json").write_text(json.dumps(seed))

    store = JobStore(tmp_path / "jobs")
    assert await review_sets.seed_review_sets(store) == [{"job_id": JOB_ID, "title": seed["title"]}]
    assert await store.load(invalid_id) is None
    assert await store.load(UUID(JOB_ID)) is not None
    assert any("invalid.json" in msg and f"result.{field}" in msg for msg in caplog.messages)


async def test_seed_normalizes_urls_and_lineage_beside_valid_job(tmp_path, monkeypatch):
    from app.services import review_sets

    seeds = tmp_path / "seeds"
    seeds.mkdir()
    monkeypatch.setattr(main.app_settings, "review_sets_dir", seeds)
    seed = json.loads(SET.read_text())
    (seeds / SET.name).write_text(json.dumps(seed))
    record = seed["cache"]["job"]
    imported_id = UUID(int=2)
    record["id"] = str(imported_id)
    record["input"]["source_uri"] = "urn:example:source"
    result = record["result"]
    result["metadata"] = {"proposition_source_uri": "file:///example"}
    result["individuals"][0]["url"] = "javascript:void(0)"
    result["properties"][0]["alternates"][0]["folio_iri"] = "javascript:void(0)"
    result["individuals"][0]["alternates"][0]["folio_iri"] = "http://example.test/official"
    ann = result["annotations"][0]
    ann["id"] = "tag_A-1.2:3"
    ann["concepts"][0].update(
        branch_color="#aBc",
        folio_iri="data:text/plain,probe",
        peer_iri="https://example.test/peer",
        folio_see_also=["//example.test/relative", "http://example.test/source"],
    )
    ann["lineage"] = [
        {"stage": "resolution", "action": "enriched", "confidence": 1},
        {"stage": "unrecognized", "action": 'review" data-review-probe="', "detail": "Keep this detail"},
    ]
    (seeds / "sanitized.json").write_text(json.dumps(seed))

    store = JobStore(tmp_path / "jobs")
    assert {entry["job_id"] for entry in await review_sets.seed_review_sets(store)} == {JOB_ID, str(imported_id)}
    job = await store.load(imported_id)
    assert job.input.source_uri is None
    assert job.result.metadata["proposition_source_uri"] is None
    assert job.result.individuals[0].url is None
    assert job.result.properties[0].alternates[0].folio_iri is None
    assert job.result.individuals[0].alternates[0].folio_iri == "http://example.test/official"
    tag = job.result.annotations[0]
    concept = tag.concepts[0]
    assert tag.id == "tag_A-1.2:3"
    assert concept.branch_color == "#aBc"
    assert concept.folio_iri is None
    assert concept.peer_iri == "https://example.test/peer"
    assert concept.folio_see_also == ["http://example.test/source"]
    assert [(event.stage, event.action) for event in tag.lineage] == [("resolution", "enriched"), ("", "")]
    assert tag.lineage[1].detail == "Keep this detail"


async def test_seed_checks_serialized_job_before_publication(tmp_path, monkeypatch, caplog):
    from app.services import review_sets

    seeds = tmp_path / "seeds"
    seeds.mkdir()
    monkeypatch.setattr(main.app_settings, "review_sets_dir", seeds)
    seed = json.loads(SET.read_text())
    (seeds / SET.name).write_text(json.dumps(seed))
    bad_id = UUID(int=3)
    seed["cache"]["job"]["id"] = str(bad_id)
    (seeds / "round-trip.json").write_text(json.dumps(seed))

    dump = Job.model_dump_json

    def broken_serializer(job, **kwargs):
        serialized = dump(job, **kwargs)
        if job.id == bad_id:
            data = json.loads(serialized)
            data["result"]["annotations"][0]["concepts"][0]["confidence"] = None
            return json.dumps(data)
        return serialized

    monkeypatch.setattr(Job, "model_dump_json", broken_serializer)
    store = JobStore(tmp_path / "jobs")
    assert await review_sets.seed_review_sets(store) == [{"job_id": JOB_ID, "title": seed["title"]}]
    assert not (store.base_dir / f"{bad_id}.json").exists()
    assert any("round-trip.json" in msg and "result.annotations.0.concepts.0.confidence" in msg
               for msg in caplog.messages)


async def test_ordinary_html_export_escapes_attributes_and_limits_links_and_colors(tmp_path, monkeypatch, client):
    from html.parser import HTMLParser

    from app.api.routes import export

    class Tags(HTMLParser):
        def __init__(self):
            super().__init__()
            self.tags = []

        def handle_starttag(self, name, attrs):
            self.tags.append((name, dict(attrs)))

    store = JobStore(tmp_path)
    monkeypatch.setattr(export, "_job_store", store)
    job = Job.model_validate(json.loads(SET.read_text())["cache"]["job"])
    first, second, third, fourth = [ann.concepts[0] for ann in job.result.annotations]
    first.branch_color = '#123456" data-review-probe="'
    first.folio_iri = "javascript:void(0)"
    second.branch_color = "#aBc"
    second.folio_iri = 'https://example.test/concept?q="x"&b=y'
    second.branches = ['Branch "quoted" & <text>']
    third.branch_color = "#11223344"
    third.folio_iri = "//example.test/relative"
    fourth.branch_color = "#123456"
    fourth.folio_iri = "http://example.test/witness"
    await store.save(job)

    response = await client.get(f"/enrich/{job.id}/export?format=html")
    assert response.status_code == 200
    parser = Tags()
    parser.feed(response.text)
    assert not any("data-review-probe" in attrs for _, attrs in parser.tags)
    links = [attrs["href"] for tag, attrs in parser.tags if tag == "a"]
    assert links == ['https://example.test/concept/html?q="x"&b=y', "http://example.test/witness/html"]
    spans = [attrs for _, attrs in parser.tags if attrs.get("class") == "folio-annotation"]
    assert [attrs["style"].split("background-color: ")[1] for attrs in spans] == [
        "#2196F318;", "#aaBBcc18;", "#11223344;", "#12345618;",
    ]
    assert spans[1]["data-branch"] == second.branches[0]
    assert spans[1]["data-iri"] == second.folio_iri
