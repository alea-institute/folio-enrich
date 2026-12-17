import json

import pytest
from uuid import UUID

from app.api.routes import enrich, export
from app.config import settings
from app.services.review_sets import seed_review_sets
from tests.test_review_sets import JOB_ID, JOB_URL, SET, review_precondition
from tests.test_review_set_writes import layer_precondition, swap_target


async def test_review_export_keeps_verdicts_and_original_candidates(client, job_store, monkeypatch, review_seed_dir):
    monkeypatch.setattr(settings, "review_sets_enabled", True)
    monkeypatch.setattr(enrich, "_job_store", job_store)
    monkeypatch.setattr(export, "_job_store", job_store)
    await seed_review_sets(job_store)

    route = f"{JOB_URL}/review-export"
    initial = await client.get(route)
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
        response = await client.post(f"{JOB_URL}/annotations/{tag}/{action}", json=payload)
        assert response.status_code == 200, response.text

    # A retry from a stale view must still keep the promoted concept.
    retry = await client.post(f"{JOB_URL}/annotations/force/promote", json=second_swap)
    assert retry.status_code == 409
    current = next(ann for ann in (await client.get(JOB_URL)).json()["result"]["annotations"] if ann["id"] == "force")
    same_primary = await client.post(
        f"{JOB_URL}/annotations/force/promote", json={**review_precondition(current), "concept_index": 0, "candidate_id": swap_target(current, "annotations", 0)},
    )
    assert same_primary.status_code == 200
    assert same_primary.json()["status"] == "already_primary"

    result = (await client.get(route)).json()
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

    existing = await client.get(f"{JOB_URL}/export")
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
        exported = await client.get(f"{JOB_URL}/review-export")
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
        request = await client.post(f"{JOB_URL}/{layer}/{tag_id}/{action}", json={**expected, "candidate_id": swap_target(displayed, layer)})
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
        reply = await client.post(swap_route, json={**expected, "candidate_id": swap_target(current, layer)})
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
    exported = (await client.get(f"{JOB_URL}/review-export")).json()
    row = next(row for row in exported["tags"] if row["tag_id"] == tag_id)
    assert row["original_record"]["primary"] == primary
    assert row["original_record"]["backups"][0] == alternate

    if unlinked:
        assert row["original_record"]["primary"] is None
        assert row["original_record"]["null_candidate_ids"] == {"0": swap_target(original, layer, 0)}
        assert row["final_concept_iri"] is None
        assert row["final_concept_label"] == "No class"


async def test_merged_main_job_recovers_class_provenance_once_and_flags_missing_originals(
    client, job_store, monkeypatch, tmp_path,
):
    monkeypatch.setattr(settings, "review_sets_enabled", True)
    monkeypatch.setattr(settings, "review_sets_dir", tmp_path)
    monkeypatch.setattr(enrich, "_job_store", job_store)
    payload = json.loads(SET.read_text())
    stored = payload["cache"]["job"]
    (tmp_path / SET.name).write_text(json.dumps(payload))
    stored.update(review_set=payload["title"], review_set_source=SET.name)
    force = next(tag for tag in stored["result"]["annotations"] if tag["id"] == "force")
    initial = force["concepts"]
    force["review_original_concepts"] = initial
    force["concepts"] = [{**initial[1], "state": "confirmed"}, {**initial[0], "state": "backup"}, initial[2]]
    force.update(
        state="confirmed", reviewer_verdict="swapped", review_revision=1,
        lineage=[{"stage": "user", "action": "user_promotion", "detail": "Promoted 'Civil Rights Claim'"}],
    )
    disk = job_store.base_dir / f"{JOB_ID}.json"
    disk.write_text(json.dumps(stored))  # Merged main wrote the class-only provenance field.
    job = (await client.get(JOB_URL)).json()
    current = next(tag for tag in job["result"]["annotations"] if tag["id"] == "force")
    assert current["concepts"][0]["folio_label"] == "Civil Rights Claim"
    assert current["review_revision"] == 1
    assert current["reviewer_verdict"] == "swapped"
    assert (await client.post(f"{JOB_URL}/annotations/force/confirm", json=review_precondition(current))).status_code == 200

    response = await client.get(f"{JOB_URL}/review-export")
    assert response.status_code == 200
    exported = response.json()
    rows = {row["tag_id"]: row for row in exported["tags"]}
    assert exported["original_unrecoverable_count"] == 2
    original = rows["force"]["original_record"]
    assert original["primary"]["folio_label"] == "Excessive Force Claim"
    assert original["primary"]["state"] == initial[0]["state"]
    assert original["backups"][0]["reason"] == initial[1]["reason"]
    assert original["backups"][0]["candidate_id"] == current["concepts"][0]["candidate_id"]
    assert rows["force"]["reviewer_verdict"] == "confirmed"
    assert rows["force"]["final_concept_label"] == "Civil Rights Claim"
    assert "original_unrecoverable" not in rows["force"]
    for name in ("claim-property", "vale"):
        assert rows[name]["original_unrecoverable"] is True
        assert rows[name]["original_record"] is None

    persisted = disk.read_bytes()
    assert json.loads(persisted)["review_candidates_initialized"] is True
    assert await seed_review_sets(job_store) == [{"job_id": JOB_ID, "title": payload["title"]}]
    assert await job_store.load(UUID(JOB_ID)) is not None
    assert disk.read_bytes() == persisted
    assert (await client.get(f"{JOB_URL}/review-export")).content == response.content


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
    assert (await client.post(f"{route}/swap", json=displayed)).status_code == 400
    swapped = await client.post(f"{route}/swap", json={**displayed, "candidate_id": ids[1]})
    assert swapped.status_code == 200, swapped.text
    updated = swapped.json()["annotation"]
    assert [swap_target(updated, layer, index) for index in (0, 1)] == ids[::-1]
    after = precondition(updated)
    same_revision_wrong_candidate = {**displayed, "review_revision": after["review_revision"]}
    assert after["expected_primary"] == {**displayed["expected_primary"], "candidate_id": ids[1]}
    rows = (await client.get(f"{JOB_URL}/review-export")).json()["tags"]
    exported = next(row for row in rows if row["tag_id"] == tag_id)
    assert exported["final_candidate_id"] == ids[1]
    assert exported["original_record"]["primary"]["candidate_id"] == ids[0]
    for stale in (displayed, same_revision_wrong_candidate):
        verdict = await client.post(f"{route}/reject", json=stale)
        assert verdict.status_code == 409
        assert tag_from((await client.get(JOB_URL)).json()) == updated
