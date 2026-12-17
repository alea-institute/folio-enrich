from app.api.routes import enrich, export
from app.services.review_sets import seed_review_sets
from tests.test_review_sets import JOB_ID, JOB_URL


async def test_review_export_keeps_verdicts_and_original_candidates(client, job_store, monkeypatch):
    monkeypatch.setattr(enrich, "_job_store", job_store)
    monkeypatch.setattr(export, "_job_store", job_store)
    await seed_review_sets(job_store)

    route = f"{JOB_URL}/review-export"
    initial = await client.get(route)
    assert initial.status_code == 200
    assert all(tag["reviewer_verdict"] == "unreviewed" for tag in initial.json()["tags"])
    assert initial.headers["content-disposition"] == f'attachment; filename="review-{JOB_ID}.json"'

    second_swap = {"concept_index": 2, "expected_iri": "https://example.org/review/police-misconduct"}
    for tag, action, payload in (
        ("force", "promote", {"concept_index": 1}),
        ("force", "promote", second_swap),
        ("force", "promote", second_swap),  # Retry must keep the promoted concept.
        ("log", "reject", None),
        ("complaint", "confirm", None),
    ):
        response = await client.post(f"{JOB_URL}/annotations/{tag}/{action}", json=payload)
        assert response.status_code == 200, response.text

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
