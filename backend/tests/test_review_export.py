import asyncio
import io
import json
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest
from uuid import UUID

from app.api.routes import enrich, export
from app.config import settings
from app.services.review_sets import seed_review_sets
from app.storage.feedback_store import FeedbackStore
from tests.test_review_sets import JOB_ID, JOB_URL, SET, get_review_export, review_operation, review_precondition
from tests.test_review_set_writes import layer_precondition, swap_target


REVIEW_SOURCE = {
    "reply_completion": {"from_url": True, "tag_color": False, "document_id": None},
    "document_id": "Harness document № 1",
    "placement_version": 2**53 - 1,
    "sha256": "a3" * 32,
}
EXTENDED_REVIEW_SOURCE = {
    **REVIEW_SOURCE,
    "harness_version": 3,
    "harness_details": {
        "alternates": [
            {"from_url": "javascript:opaque()", "<marker>": "<b>opaque</b>", "weight": 0.5},
            True, False, None, -(2**53 - 1), -0.0,
        ],
    },
}
LAYERS = [("annotations", "force"), ("properties", "claim-property"), ("individuals", "vale")]


@pytest.fixture
def review_source_seed(tmp_path, monkeypatch, job_store):
    from app.api.routes import feedback

    seeds = tmp_path / "seeds"
    seeds.mkdir()
    monkeypatch.setattr(settings, "review_sets_enabled", True)
    monkeypatch.setattr(settings, "review_sets_dir", seeds)
    monkeypatch.setattr(enrich, "_job_store", job_store)
    monkeypatch.setattr(feedback, "_feedback_store", FeedbackStore(tmp_path / "feedback"))
    payload = json.loads(SET.read_text())
    payload["cache"]["job"]["result"].setdefault("metadata", {})["review_source"] = REVIEW_SOURCE
    return seeds / SET.name, payload


@pytest.mark.parametrize("binding", [REVIEW_SOURCE, EXTENDED_REVIEW_SOURCE], ids=["legacy", "extended"])
async def test_job_source_survives_review_note_and_post_job_writes(client, job_store, review_source_seed, binding):
    path, payload = review_source_seed
    payload["cache"]["job"]["result"]["metadata"]["review_source"] = binding
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert await seed_review_sets(job_store)

    def assert_binding(actual):
        assert actual == binding
        assert json.dumps(actual, sort_keys=True) == json.dumps(binding, sort_keys=True)
        assert json.dumps(actual) == json.dumps(binding)  # Key order and scalar types also survive.

    def stored_binding_bytes(raw):
        marker = raw.split('"review_source": ', 1)[1]
        _, end = json.JSONDecoder().raw_decode(marker)
        return marker[:end].encode("utf-8")

    job_path = job_store.base_dir / f"{JOB_ID}.json"
    initial_bytes = stored_binding_bytes(job_path.read_text(encoding="utf-8"))

    async def read_job():
        job = (await client.get(JOB_URL)).json()
        assert_binding(job["result"]["metadata"]["review_source"])
        on_disk = job_path.read_text(encoding="utf-8")
        assert_binding(json.loads(on_disk)["result"]["metadata"]["review_source"])
        assert stored_binding_bytes(on_disk) == initial_bytes
        assert_binding((await get_review_export(client, f"{JOB_URL}/review-export")).json()["job_content"])
        return job

    job = await read_job()
    for layer, tag_id in LAYERS:
        for action in ("confirm", "swap", "reject", "restore"):
            tag = next(tag for tag in job["result"][layer] if tag["id"] == tag_id)
            expected = review_precondition(tag) if layer == "annotations" else layer_precondition(tag, layer)
            if action == "swap":
                expected["candidate_id"] = swap_target(tag, layer)
            response = await client.post(f"{JOB_URL}/{layer}/{tag_id}/{action}", json=review_operation(expected))
            assert response.status_code == 200, response.text
            job = await read_job()

    force = next(tag for tag in job["result"]["annotations"] if tag["id"] == "force")
    feedback = {"annotation_id": "force", "rating": "up", **review_precondition(force)}
    rated = await client.post(f"{JOB_URL}/feedback", json=review_operation(feedback))
    assert rated.status_code == 201, rated.text
    await read_job()
    before_note = (await get_review_export(client, f"{JOB_URL}/review-export")).json()
    note = await client.post(f"{JOB_URL}/feedback", json=review_operation({**feedback, "note_only": True, "comment": "Review note"}))
    assert note.status_code == 201, note.text
    await read_job()
    after_note = (await get_review_export(client, f"{JOB_URL}/review-export")).json()
    assert after_note["tags"] == before_note["tags"]
    assert after_note["exported_revision"] == before_note["exported_revision"] + 1
    override = await client.patch(f"{JOB_URL}/post-job", json=review_operation({"review_before_continuing": True}))
    assert override.status_code == 200, override.text
    await read_job()


@pytest.mark.parametrize("present", [True, False])
async def test_empty_export_includes_job_content(client, job_store, review_source_seed, present):
    path, payload = review_source_seed
    result = payload["cache"]["job"]["result"]
    for layer, _ in LAYERS:
        result[layer] = []
    if not present:
        result["metadata"].pop("review_source")
    path.write_text(json.dumps(payload))
    assert await seed_review_sets(job_store)
    exported = await get_review_export(client, f"{JOB_URL}/review-export")
    assert exported.status_code == 200
    assert exported.json()["tags"] == []
    assert exported.json()["job_content"] == (REVIEW_SOURCE if present else None)
    assert exported.json()["exported_revision"] == 0


@pytest.mark.parametrize("binding,field", [
    (None, "review_source"), ([], "review_source"),
    *[({key: value for key, value in EXTENDED_REVIEW_SOURCE.items() if key != required}, "review_source")
      for required in REVIEW_SOURCE],
    ({**REVIEW_SOURCE, "sha256": "A" * 64}, "review_source.sha256"),
    ({**REVIEW_SOURCE, "sha256": "a" * 63}, "review_source.sha256"),
    *[({**REVIEW_SOURCE, "placement_version": value}, "review_source.placement_version")
      for value in (True, 1.0, "1", -1, 2**53)],
    ({**REVIEW_SOURCE, "document_id": 23}, "review_source.document_id"),
    ({**REVIEW_SOURCE, "document_id": ""}, "review_source.document_id"),
    ({**REVIEW_SOURCE, "reply_completion": []}, "review_source.reply_completion"),
    *[({**REVIEW_SOURCE, "reply_completion": {"tag": value}}, "review_source.reply_completion")
      for value in (1, "true", {})],
])
async def test_malformed_job_source_is_skipped_with_reason(
    binding, field, job_store, review_source_seed, caplog,
):
    path, payload = review_source_seed
    payload["cache"]["job"]["result"]["metadata"]["review_source"] = binding
    path.write_text(json.dumps(payload))
    assert await seed_review_sets(job_store) == []
    assert await job_store.load(UUID(JOB_ID)) is None
    assert f"Could not load review set {path.name}: result.metadata.{field}:" in caplog.text


def binding_at_size_limit():
    binding = {**REVIEW_SOURCE, "extension": ""}
    size = len(json.dumps(binding, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    pairs, remainder = divmod(8192 - size, 2)
    return {**binding, "extension": "é" * pairs + "a" * remainder}


@pytest.mark.parametrize("extension,reason", [
    ({"extension": binding_at_size_limit()["extension"] + "a"}, "serialized size exceeds 8192 bytes"),
    ({"extension": [{"nested": [[]]}]}, "nesting depth exceeds 4"),
    ({"extension": [float("nan")]}, "expected a finite number"),
    ({"extension": float("inf")}, "expected a finite number"),
    ({"extension": 2**53}, "expected a JavaScript-safe integer"),
    ({"extension": -(2.0**53)}, "expected a JavaScript-safe integer"),
    ({"extension": {"\ud800": None}}, "expected strings encodable as UTF-8"),
])
async def test_job_source_limits_are_logged(extension, reason, job_store, review_source_seed, caplog):
    path, payload = review_source_seed
    payload["cache"]["job"]["result"]["metadata"]["review_source"] = {**REVIEW_SOURCE, **extension}
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert await seed_review_sets(job_store) == []
    assert await job_store.load(UUID(JOB_ID)) is None
    assert f"Could not load review set {path.name}: result.metadata.review_source: {reason}" in caplog.text


async def test_job_source_accepts_8192_serialized_utf8_bytes(client, job_store, review_source_seed):
    path, payload = review_source_seed
    binding = binding_at_size_limit()
    payload["cache"]["job"]["result"]["metadata"]["review_source"] = binding
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert await seed_review_sets(job_store)
    exported = await get_review_export(client, f"{JOB_URL}/review-export")
    assert exported.status_code == 200
    assert exported.json()["job_content"] == binding


@pytest.mark.parametrize("layer,tag_id,scenario", [
    ("annotations", "force", "classExportTiming"),
    ("properties", "claim-property", "propertyExportTiming"),
    ("individuals", "vale", "individualExportTiming"),
])
async def test_review_export_revision_tracks_committed_verdicts(
    layer, tag_id, scenario, client, job_store, monkeypatch, review_source_seed,
):
    node = shutil.which("node")
    assert node, "The held-write integration test requires Node"
    path, payload = review_source_seed
    path.write_text(json.dumps(payload))
    assert await seed_review_sets(job_store)

    write_started = asyncio.Event()
    release_write = asyncio.Event()
    update = job_store.settle_review_operation
    armed = False

    async def hold_update(*args, **kwargs):
        if armed:
            write_started.set()
            await release_write.wait()
        return await update(*args, **kwargs)

    monkeypatch.setattr(job_store, "settle_review_operation", hold_update)
    monkeypatch.setattr(export, "_job_store", job_store)
    repo = Path(__file__).resolve().parents[2]
    process = await asyncio.create_subprocess_exec(
        node, str(repo / "backend/tests/browser/review_set_ui.cjs"),
        "--real-export", str(repo / "frontend"), scenario,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )

    async def handle(command):
        nonlocal armed
        operation = command["operation"]
        result = None
        if operation == "hold":
            armed = True
        elif operation == "entered":
            await asyncio.wait_for(write_started.wait(), timeout=5)
        elif operation == "release":
            release_write.set()
        else:
            assert operation == "request"
            response = await client.request(command["method"], command["url"], json=command["body"])
            result = {"status": response.status_code, "json": response.json()}
        process.stdin.write((json.dumps({"id": command["id"], "result": result}) + "\n").encode())
        await process.stdin.drain()

    tasks = []
    try:
        while line := await asyncio.wait_for(process.stdout.readline(), timeout=10):
            if line.decode().strip() == f"PASS real route {scenario}":
                break
            tasks.append(asyncio.create_task(handle(json.loads(line))))
        else:
            pytest.fail((await process.stderr.read()).decode())
        await asyncio.gather(*tasks)
        process.stdin.close()
        assert await asyncio.wait_for(process.wait(), timeout=5) == 0
    finally:
        release_write.set()
        if process.returncode is None:
            process.kill()
            await process.wait()
        await asyncio.gather(*tasks, return_exceptions=True)

    after = (await get_review_export(client, f"{JOB_URL}/review-export")).json()
    tag = next(tag for tag in (await client.get(JOB_URL)).json()["result"][layer] if tag["id"] == tag_id)
    expected = review_precondition(tag) if layer == "annotations" else layer_precondition(tag, layer)
    expected["review_revision"] -= 1
    stale = await client.post(f"{JOB_URL}/{layer}/{tag_id}/confirm", json=review_operation(expected))
    assert stale.status_code == 409
    assert after["exported_revision"] == 2
    assert (await get_review_export(client, f"{JOB_URL}/review-export")).json() == after
    with_dismissed = (await get_review_export(client, f"{JOB_URL}/export?format=json&include_dismissed=true")).json()
    assert any(row.get("id") == tag_id or (
        layer == "annotations" and row["span"]["text"] == tag["span"]["text"]
    ) for row in with_dismissed[layer])


async def test_review_export_keeps_verdicts_and_original_candidates(client, job_store, monkeypatch, review_seed_dir):
    monkeypatch.setattr(settings, "review_sets_enabled", True)
    monkeypatch.setattr(enrich, "_job_store", job_store)
    monkeypatch.setattr(export, "_job_store", job_store)
    await seed_review_sets(job_store)

    route = f"{JOB_URL}/review-export"
    initial = await get_review_export(client, route)
    assert initial.status_code == 200
    assert all(tag["reviewer_verdict"] == "unreviewed" for tag in initial.json()["tags"])
    assert initial.headers["content-disposition"] == f'attachment; filename="review-{JOB_ID}.json"'

    second_swap = None
    for tag, action, index in (
        ("force", "promote", 1),
        ("force", "promote", 2),
        ("log", "reject", None),
        ("complaint", "confirm", None),
    ):
        job = (await client.get(JOB_URL)).json()
        annotation = next(ann for ann in job["result"]["annotations"] if ann["id"] == tag)
        payload = review_precondition(annotation)
        if index is not None:
            payload["concept_index"] = index
            payload["candidate_id"] = swap_target(annotation, "annotations", index)
        if index == 2:
            second_swap = payload
        response = await client.post(f"{JOB_URL}/annotations/{tag}/{action}", json=review_operation(payload))
        assert response.status_code == 200, response.text

    # A retry from a stale view must still keep the promoted concept.
    retry = await client.post(f"{JOB_URL}/annotations/force/promote", json=review_operation(second_swap))
    assert retry.status_code == 409
    current = next(ann for ann in (await client.get(JOB_URL)).json()["result"]["annotations"] if ann["id"] == "force")
    same_primary = await client.post(
        f"{JOB_URL}/annotations/force/promote", json=review_operation({**review_precondition(current), "concept_index": 0, "candidate_id": swap_target(current, "annotations", 0)}),
    )
    assert same_primary.status_code == 200
    assert same_primary.json()["status"] == "already_primary"

    result = (await get_review_export(client, route)).json()
    assert result["job_id"] == result["document_id"] == JOB_ID
    rows = {tag["tag_id"]: tag for tag in result["tags"]}
    assert result["original_unrecoverable_count"] == 0
    assert len(result["tags"]) == len(rows) == 6
    for tag_id, verdict, iri, label in (
        ("force", "swapped", "police-misconduct", "Police Misconduct"),
        ("log", "rejected", "evidence", "Documentary Evidence"),
        ("complaint", "confirmed", "complaint", "Complaint"),
        ("witness", "unreviewed", "witness", "Witness"),
        ("claim-property", "unreviewed", "claims", "Claims"),
        ("vale", "unreviewed", "police-officer", "Police Officer"),
    ):
        row = rows[tag_id]
        assert row["reviewer_verdict"] == verdict
        assert row["final_concept_iri"] == f"https://example.org/review/{iri}"
        assert row["final_concept_label"] == label
        assert row["job_id"] == row["document_id"] == JOB_ID

    original_force = rows["force"]["original_record"]
    assert original_force["primary"]["folio_label"] == "Excessive Force Claim"
    assert [(b["folio_label"], b["sources"]) for b in original_force["backups"]] == [
        ("Civil Rights Claim", ["Model A"]), ("Police Misconduct", ["Model B"])
    ]
    assert original_force["backups"][0]["reason"] == "Captures the rights violation at a broader level."
    assert rows["force"]["layer"] == "class"
    assert rows["force"]["span"] == {"start": 25, "end": 46, "text": "Excessive Force Claim"}
    assert rows["claim-property"]["layer"] == "property"
    assert rows["vale"]["layer"] == "individual"

    existing = await get_review_export(client, f"{JOB_URL}/export")
    assert existing.status_code == 200
    assert "Documentary Evidence" not in existing.text

@pytest.mark.parametrize("layer,tag_id", [
    ("annotations", "force"), ("properties", "claim-property"), ("individuals", "vale"),
])
@pytest.mark.parametrize("supplied_snapshot", [[], [{"folio_label": "Forged"}], {"invalid": True}])
async def test_import_owns_original_export_bytes_through_review_writes(
    layer, tag_id, supplied_snapshot, client, job_store, monkeypatch, tmp_path,
):
    monkeypatch.setattr(settings, "review_sets_enabled", True)
    monkeypatch.setattr(settings, "review_sets_dir", tmp_path)
    monkeypatch.setattr(enrich, "_job_store", job_store)
    payload = json.loads(SET.read_text())
    result = payload["cache"]["job"]["result"]
    tag = next(tag for tag in result[layer] if tag["id"] == tag_id)
    tag["review_original_candidates"] = supplied_snapshot
    tag["review_original_concepts"] = supplied_snapshot
    path = tmp_path / SET.name
    path.write_text(json.dumps(payload))
    assert await seed_review_sets(job_store)

    async def original_bytes():
        exported = await get_review_export(client, f"{JOB_URL}/review-export")
        assert exported.status_code == 200
        rows = exported.json()["tags"]
        # Extract the original JSON value as emitted on the wire for this tag.
        row = rows.index(next(row for row in rows if row["tag_id"] == tag_id))
        block = exported.text.split('"original_record":')[row + 1]
        _, end = json.JSONDecoder().raw_decode(block)
        return block[:end].encode()

    original = await original_bytes()
    record = json.loads(original)
    assert record["primary"]["folio_label"] == {
        "annotations": "Excessive Force Claim", "properties": "Claims", "individuals": "Police Officer",
    }[layer]
    assert [candidate["folio_label"] for candidate in record["backups"]] == {
        "annotations": ["Civil Rights Claim", "Police Misconduct"],
        "properties": ["Asserted"], "individuals": ["Public Official"],
    }[layer]

    swap = "swap"
    for action in (swap, "reject", "restore", swap, "reject"):
        job = (await client.get(JOB_URL)).json()
        displayed = next(tag for tag in job["result"][layer] if tag["id"] == tag_id)
        expected = review_precondition(displayed) if layer == "annotations" else layer_precondition(displayed, layer)
        request = await client.post(f"{JOB_URL}/{layer}/{tag_id}/{action}", json=review_operation({**expected, "candidate_id": swap_target(displayed, layer)}))
        assert request.status_code == 200, request.text
        assert await original_bytes() == original

    if layer == "annotations":
        tag["concepts"][0]["folio_label"] = "Changed seed"
    elif layer == "properties":
        tag["folio_label"] = "Changed seed"
    else:
        tag["class_links"][0]["folio_label"] = "Changed seed"
    path.write_text(json.dumps(payload))
    assert await seed_review_sets(job_store)
    assert await original_bytes() == original


CANDIDATE_FIELDS = {
    "annotations": set("""
        candidate_id concept_text folio_iri folio_label folio_definition branches branch_color
        confidence source match_type state reason sources hierarchy_path iri_hash children_count
        translations folio_examples folio_notes folio_see_also folio_source folio_alt_labels
        folio_editorial_note folio_comment folio_description folio_history_note folio_country
        folio_deprecated region peer_iri peer_label peer_branches drifted
    """.split()),
    "properties": set("""
        candidate_id folio_iri folio_label folio_definition folio_examples folio_alt_labels domain_iris
        range_iris inverse_of_iri inverse_of_label confidence source match_type reason sources
    """.split()),
    "individuals": set("""
        candidate_id annotation_id folio_iri folio_label folio_definition branch relationship confidence reason sources
    """.split()),
}


@pytest.mark.parametrize("layer,tag_id,unlinked", [
    ("annotations", "force", False),
    ("properties", "claim-property", False), ("individuals", "vale", False), ("individuals", "vale", True),
])
async def test_typed_candidates_round_trip_without_changing_tag_identity(
    layer, tag_id, unlinked, client, job_store, monkeypatch, tmp_path,
):
    monkeypatch.setattr(settings, "review_sets_enabled", True)
    monkeypatch.setattr(settings, "review_sets_dir", tmp_path)
    monkeypatch.setattr(enrich, "_job_store", job_store)
    payload = json.loads(SET.read_text())
    tag = next(item for item in payload["cache"]["job"]["result"][layer] if item["id"] == tag_id)
    if layer == "annotations":
        for i, concept in enumerate(tag["concepts"][:2]):
            concept.update(
                state="preliminary" if i == 0 else "backup",
                reason=f"Class evidence {i}", sources=[f"Model {i}"],
                region="shared", peer_iri=f"https://example.org/peer/{i}", peer_label=f"Peer {i}",
                peer_branches=[f"Peer branch {i}"], drifted=bool(i),
                folio_definition=f"Class definition {i}", translations={"fr": f"Terme {i}"},
                folio_alt_labels=[f"Alias {i}"], hierarchy_path=[f"Superclass {i}"],
            )
    elif layer == "properties":
        for candidate, name in ((tag, "claim"), (tag["alternates"][0], "assert")):
            candidate.update(
                folio_definition=f"Definition {name}", domain_iris=[f"https://example.org/{name}/domain"],
                range_iris=[f"https://example.org/{name}/range"],
                inverse_of_iri=f"https://example.org/{name}/inverse",
                inverse_of_label=f"Inverse {name}",
                folio_examples=[name], folio_alt_labels=[f"Other {name}"],
                match_type="preferred" if name == "claim" else "alternative",
                confidence=0.85 if name == "claim" else 0.13,
                source="aho_corasick" if name == "claim" else "llm",
            )
    else:
        tag.update(normalized_form="Vale", url="https://example.org/vale")
        second = {"folio_iri": "https://example.org/second", "folio_label": "Second", "confidence": 0.98}
        tag["class_links"][0].update(
            annotation_id="force", branch="Role", confidence=0.77, relationship="is_a",
            folio_definition="Police role", reason="Primary evidence", sources=["Model A"],
        )
        tag["alternates"][0].update(
            annotation_id="log", branch="Person", confidence=0.21, relationship="plays",
            folio_definition="Public role",
        )
        tag["class_links"] = [] if unlinked else [*tag["class_links"], second]
    (tmp_path / SET.name).write_text(json.dumps(payload))
    assert await seed_review_sets(job_store)

    async def displayed():
        return next(item for item in (await client.get(JOB_URL)).json()["result"][layer] if item["id"] == tag_id)

    original = await displayed()
    swap_route = f"{JOB_URL}/{layer}/{tag_id}/swap"

    async def swap(current):
        expected = review_precondition(current) if layer == "annotations" else layer_precondition(current, layer)
        reply = await client.post(swap_route, json=review_operation({**expected, "candidate_id": swap_target(current, layer)}))
        assert reply.status_code == 200, reply.text
        return reply.json()["annotation"]

    promoted = await swap(original)
    keys = CANDIDATE_FIELDS[layer]
    primary, alternate, *_ = original["review_original_candidates"]
    assert set(alternate) == keys
    if primary is not None:
        assert set(primary) == keys
    if layer == "annotations":
        assert promoted["concepts"] == [original["concepts"][1], original["concepts"][0], *original["concepts"][2:]]
        assert promoted["state"] == "confirmed"
        for candidate, source in zip(promoted["concepts"][:2], reversed(tag["concepts"][:2])):
            for field, value in source.items():
                assert candidate[field] == value
    elif layer == "properties":
        assert {key: promoted[key] for key in keys} == original["alternates"][0]
        assert promoted["alternates"][0] == {key: original[key] for key in keys}
        for source, candidate in ((tag, promoted["alternates"][0]), (tag["alternates"][0], promoted)):
            for field in ("folio_iri", "folio_label", "folio_definition", "domain_iris", "range_iris",
                          "inverse_of_iri", "inverse_of_label", "folio_examples", "folio_alt_labels", "match_type",
                          "confidence", "source", "reason", "sources"):
                assert candidate[field] == source[field]
    else:
        assert promoted["class_links"] == [original["alternates"][0], *original["class_links"][1:]]
        assert promoted["alternates"] == [None if unlinked else original["class_links"][0]]
        for field, value in tag["alternates"][0].items():
            assert promoted["class_links"][0][field] == value
        if not unlinked:
            for field, value in tag["class_links"][0].items():
                assert promoted["alternates"][0][field] == value
            for field, value in second.items():
                assert promoted["class_links"][1][field] == value
    restored = await swap(promoted)
    assert restored["state"] == "confirmed"
    assert restored["reviewer_verdict"] == "swapped"
    assert restored["review_revision"] == 2
    unchanged = {field: value for field, value in restored.items() if field not in {"review_revision", "reviewer_verdict", "state", "lineage"}}
    assert unchanged == {field: value for field, value in original.items() if field not in {"state", "lineage"}}
    if layer == "annotations":
        assert restored["concepts"][0]["state"] == "preliminary"
        assert [event["action"] for event in restored["lineage"][-2:]] == ["user_promotion"] * 2
    else:
        assert restored["lineage"] == original["lineage"]
    exported = (await get_review_export(client, f"{JOB_URL}/review-export")).json()
    row = next(row for row in exported["tags"] if row["tag_id"] == tag_id)
    assert row["original_record"]["primary"] == primary
    assert row["original_record"]["backups"][0] == alternate

    if unlinked:
        assert row["original_record"]["primary"] is None
        assert row["original_record"]["null_candidate_ids"] == {"0": swap_target(original, layer, 0)}
        assert row["final_concept_iri"] is None
        assert row["final_concept_label"] == "No class"


async def test_origin_main_review_requires_reimport_without_changing_disk(
    client, job_store, monkeypatch, tmp_path,
):
    monkeypatch.setattr(enrich, "_job_store", job_store)
    monkeypatch.setattr(export, "_job_store", job_store)
    monkeypatch.setattr(settings, "review_sets_dir", tmp_path)
    payload = json.loads(SET.read_text())
    (tmp_path / SET.name).write_text(json.dumps(payload))
    # Use the actual pre-candidate-ID origin/main model, pinned for repeatability.
    archive = subprocess.check_output(
        ["git", "archive", "2116502684e3138d9a4a8f0b4acf43f4759bc31a", "backend/app/models"],
        cwd=Path(__file__).resolve().parents[2],
    )
    with tarfile.open(fileobj=io.BytesIO(archive)) as models:
        models.extractall(tmp_path, filter="data")
    stored = subprocess.check_output([sys.executable, "-c", """
import json
import sys
from app.models.job import Job

seed = json.load(sys.stdin)
job = Job.model_validate(seed["cache"]["job"])
job.review_set = seed["title"]
force = next(tag for tag in job.result.annotations if tag.id == "force")
primary = force.concepts[0].model_copy(update={"state": "preliminary"})
backup = primary.model_copy(update={"state": "backup"})
force.review_original_concepts = [primary, backup]
force.concepts = [backup.model_copy(update={"state": "confirmed"}), primary.model_copy(update={"state": "backup"})]
force.state = "confirmed"
force.reviewer_verdict = "swapped"
force.review_revision = 1
print(job.model_dump_json())
"""], input=json.dumps(payload).encode(), cwd=tmp_path / "backend")
    disk = job_store.base_dir / f"{JOB_ID}.json"
    disk.write_bytes(stored)

    for enabled in (False, True):
        monkeypatch.setattr(settings, "review_sets_enabled", enabled)
        if enabled:
            assert await seed_review_sets(job_store) == [{"job_id": JOB_ID, "title": payload["title"]}]
        response = await client.get(JOB_URL)
        assert response.status_code == 200
        job = response.json()
        assert job["reimport_required"] is True
        assert job["review_capability"]["can_write"] is False
        force = next(tag for tag in job["result"]["annotations"] if tag["id"] == "force")
        assert force["review_revision"] == 1
        assert force["reviewer_verdict"] == "swapped"
        assert "candidate_id" not in force["concepts"][0]
        rejected = await client.post(f"{JOB_URL}/annotations/force/reject")
        assert rejected.status_code == 409
        assert rejected.json()["detail"] == ("Re-import this review set" if enabled else "Review sets are turned off")
        exported = await get_review_export(client, f"{JOB_URL}/review-export")
        assert exported.status_code == (409 if enabled else 404)
        regular_export = await get_review_export(client, f"{JOB_URL}/export?format=json")
        assert regular_export.status_code == 409
        assert regular_export.json()["detail"] == "Re-import this review set"
        if enabled:
            assert exported.json()["detail"] == "Re-import this review set"
            for layer, tag_id in (("annotations", "force"), ("properties", "claim-property"), ("individuals", "vale")):
                denied = await client.post(f"{JOB_URL}/{layer}/{tag_id}/confirm")
                assert denied.status_code == 409
                assert denied.json()["detail"] == "Re-import this review set"
            denied = await client.post(f"{JOB_URL}/feedback", json=review_operation({"annotation_id": "force", "rating": "up"}))
            assert denied.status_code == 409
            assert denied.json()["detail"] == "Re-import this review set"
        assert disk.read_bytes() == stored


async def test_individual_iri_only_class_exports_null_label(client, job_store, monkeypatch, review_seed_dir):
    from tests.test_review_set_writes import get_layer_tag

    def remove_label(job):
        job.result.individuals[0].alternates[0].folio_label = None
        return True

    monkeypatch.setattr(settings, "review_sets_enabled", True)
    monkeypatch.setattr(enrich, "_job_store", job_store)
    await seed_review_sets(job_store)
    await job_store.update(UUID(JOB_ID), remove_label)
    tag = await get_layer_tag(client, "individuals")
    route = f"{JOB_URL}/individuals/{tag['id']}"
    swapped = await client.post(f"{route}/swap", json=review_operation({
        **layer_precondition(tag, "individuals"), "candidate_id": swap_target(tag, "individuals"),
    }))
    assert swapped.status_code == 200
    confirmed = await client.post(f"{route}/confirm", json=review_operation(layer_precondition(swapped.json()["annotation"], "individuals")))
    assert confirmed.status_code == 200
    exported = await get_review_export(client, f"{JOB_URL}/review-export")
    assert exported.status_code == 200
    row = next(row for row in exported.json()["tags"] if row["tag_id"] == tag["id"])
    assert row["reviewer_verdict"] == "confirmed"
    assert row["final_concept_iri"] == tag["alternates"][0]["folio_iri"]
    assert row["final_concept_label"] is None


@pytest.mark.parametrize("layer,tag_id", [
    ("annotations", "force"), ("properties", "claim-property"), ("individuals", "vale"),
])
async def test_import_distinguishes_identical_candidates_and_binds_writes_to_ids(
    layer, tag_id, client, job_store, monkeypatch, tmp_path,
):
    from app.storage.job_store import JobStore

    monkeypatch.setattr(settings, "review_sets_enabled", True)
    monkeypatch.setattr(settings, "review_sets_dir", tmp_path)
    monkeypatch.setattr(enrich, "_job_store", job_store)
    payload = json.loads(SET.read_text())
    tag = next(item for item in payload["cache"]["job"]["result"][layer] if item["id"] == tag_id)
    if layer == "annotations":
        primary = tag["concepts"][0]
        tag["concepts"] = [primary, dict(primary)]
    elif layer == "properties":
        primary = {field: value for field, value in tag.items() if field in CANDIDATE_FIELDS[layer]}
        tag["alternates"] = [dict(primary)]
    else:
        primary = tag["class_links"][0]
        tag["alternates"] = [dict(primary)]
    (tag if layer == "properties" else primary)["candidate_id"] = "forged"
    (tmp_path / SET.name).write_text(json.dumps(payload))
    assert await seed_review_sets(job_store)

    def tag_from(job):
        return next(item for item in job["result"][layer] if item["id"] == tag_id)

    original = tag_from((await client.get(JOB_URL)).json())
    ids = [swap_target(original, layer, index) for index in (0, 1)]
    assert len(set(ids)) == 2
    assert "forged" not in ids
    other_store = JobStore(tmp_path / "fresh-jobs")
    assert await seed_review_sets(other_store)
    duplicate = tag_from((await other_store.load(UUID(JOB_ID))).model_dump(mode="json"))
    assert [swap_target(duplicate, layer, index) for index in (0, 1)] == ids
    alternate = tag["concepts"][1] if layer == "annotations" else tag["alternates"][0]
    alternate["reason"] = "Changed evidence at the same position"
    (tmp_path / SET.name).write_text(json.dumps(payload))
    changed_store = JobStore(tmp_path / "changed-jobs")
    assert await seed_review_sets(changed_store)
    changed = tag_from((await changed_store.load(UUID(JOB_ID))).model_dump(mode="json"))
    assert swap_target(changed, layer, 0) == ids[0]
    assert swap_target(changed, layer, 1) != ids[1]

    def precondition(displayed):
        return review_precondition(displayed) if layer == "annotations" else layer_precondition(displayed, layer)

    route = f"{JOB_URL}/{layer}/{tag_id}"
    displayed = precondition(original)
    assert (await client.post(f"{route}/swap", json=review_operation(displayed))).status_code == 400
    swapped = await client.post(f"{route}/swap", json=review_operation({**displayed, "candidate_id": ids[1]}))
    assert swapped.status_code == 200, swapped.text
    updated = swapped.json()["annotation"]
    assert [swap_target(updated, layer, index) for index in (0, 1)] == ids[::-1]
    after = precondition(updated)
    same_revision_wrong_candidate = {**displayed, "review_revision": after["review_revision"]}
    assert after["expected_primary"] == {**displayed["expected_primary"], "candidate_id": ids[1]}
    rows = (await get_review_export(client, f"{JOB_URL}/review-export")).json()["tags"]
    exported = next(row for row in rows if row["tag_id"] == tag_id)
    assert exported["final_candidate_id"] == ids[1]
    assert exported["original_record"]["primary"]["candidate_id"] == ids[0]
    for stale in (displayed, same_revision_wrong_candidate):
        verdict = await client.post(f"{route}/reject", json=review_operation(stale))
        assert verdict.status_code == 409
        assert tag_from((await client.get(JOB_URL)).json()) == updated

@pytest.mark.parametrize("number", ["1e-400", "0.10000000000000001", "9007199254740991.1", "1e400"])
async def test_review_import_rejects_lossy_decimal(number, job_store, review_source_seed, caplog):
    path, payload = review_source_seed
    payload["cache"]["job"]["result"]["metadata"]["review_source"] = {
        **REVIEW_SOURCE, "extension": "DECIMAL_FIXTURE",
    }
    path.write_text(json.dumps(payload).replace('"DECIMAL_FIXTURE"', number), encoding="utf-8")
    assert await seed_review_sets(job_store) == []
    assert await job_store.load(UUID(JOB_ID)) is None
    assert "number cannot round-trip" in caplog.text
