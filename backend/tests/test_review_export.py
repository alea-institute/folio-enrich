import json

import pytest

from app.api.routes import enrich, export
from app.config import settings
from app.services.review_sets import seed_review_sets
from tests.test_review_sets import JOB_ID, JOB_URL, SET, review_precondition
from tests.test_review_set_writes import layer_precondition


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
        if index == 2:
            second_swap = payload
        response = await client.post(f"{JOB_URL}/annotations/{tag}/{action}", json=payload)
        assert response.status_code == 200, response.text

    # A retry from a stale view must still keep the promoted concept.
    retry = await client.post(f"{JOB_URL}/annotations/force/promote", json=second_swap)
    assert retry.status_code == 409
    current = next(ann for ann in (await client.get(JOB_URL)).json()["result"]["annotations"] if ann["id"] == "force")
    same_primary = await client.post(
        f"{JOB_URL}/annotations/force/promote", json={**review_precondition(current), "concept_index": 0},
    )
    assert same_primary.status_code == 200
    assert same_primary.json()["status"] == "already_primary"

    result = (await client.get(route)).json()
    assert result["job_id"] == result["document_id"] == JOB_ID
    rows = {tag["tag_id"]: tag for tag in result["tags"]}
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

    swap = "promote" if layer == "annotations" else "swap"
    for action in (swap, "reject", "restore", swap, "reject"):
        job = (await client.get(JOB_URL)).json()
        displayed = next(tag for tag in job["result"][layer] if tag["id"] == tag_id)
        expected = review_precondition(displayed) if layer == "annotations" else layer_precondition(displayed, layer)
        request = await client.post(f"{JOB_URL}/{layer}/{tag_id}/{action}", json={**expected, "concept_index": 1})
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


@pytest.mark.parametrize("layer,tag_id,unlinked", [
    ("properties", "claim-property", False), ("individuals", "vale", False), ("individuals", "vale", True),
])
async def test_typed_candidates_round_trip_without_changing_tag_identity(
    layer, tag_id, unlinked, client, job_store, monkeypatch, tmp_path,
):
    monkeypatch.setattr(settings, "review_sets_enabled", True)
    monkeypatch.setattr(settings, "review_sets_dir", tmp_path)
    monkeypatch.setattr(enrich, "_job_store", job_store)
    payload = json.loads(SET.read_text())
    tag = payload["cache"]["job"]["result"][layer][0]
    if layer == "properties":
        for candidate, name in ((tag, "claim"), (tag["alternates"][0], "assert")):
            candidate.update(
                folio_definition=f"Definition {name}", domain_iris=[f"https://example.org/{name}/domain"],
                range_iris=[f"https://example.org/{name}/range"],
                inverse_of_iri=f"https://example.org/{name}/inverse",
                inverse_of_label=f"Inverse {name}",
                folio_examples=[name], folio_alt_labels=[f"Other {name}"], match_type="preferred",
            )
    else:
        tag.update(normalized_form="Vale", url="https://example.org/vale")
        second = {"folio_iri": "https://example.org/second", "folio_label": "Second", "confidence": 0.98}
        tag["class_links"][0].update(annotation_id="force", branch="Role", confidence=0.77, relationship="is_a")
        tag["alternates"][0].update(annotation_id="log", branch="Person", confidence=0.21, relationship="plays")
        tag["class_links"] = [] if unlinked else [*tag["class_links"], second]
    (tmp_path / SET.name).write_text(json.dumps(payload))
    assert await seed_review_sets(job_store)

    async def displayed():
        return (await client.get(JOB_URL)).json()["result"][layer][0]

    original = await displayed()
    swap_route = f"{JOB_URL}/{layer}/{tag_id}/swap"

    async def swap(current):
        reply = await client.post(swap_route, json={**layer_precondition(current, layer), "concept_index": 1})
        assert reply.status_code == 200, reply.text
        return reply.json()["annotation"]

    promoted = await swap(original)
    if layer == "properties":
        keys = original["review_original_candidates"][0].keys()
        assert {key: promoted[key] for key in keys} == original["alternates"][0]
        assert promoted["alternates"][0] == {key: original[key] for key in keys}
        for source, candidate in ((tag, promoted["alternates"][0]), (tag["alternates"][0], promoted)):
            for field in ("folio_iri", "folio_label", "folio_definition", "domain_iris", "range_iris",
                          "inverse_of_iri", "inverse_of_label", "folio_examples", "folio_alt_labels", "match_type"):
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
    for field in ("review_revision", "reviewer_verdict", "state"):
        del restored[field]
    assert restored == original

    if unlinked:
        export = await client.get(f"{JOB_URL}/review-export")
        row = next(row for row in export.json()["tags"] if row["tag_id"] == tag_id)
        assert row["original_record"]["primary"] is None
        assert row["final_concept_iri"] is None
        assert row["final_concept_label"] == "No class"
