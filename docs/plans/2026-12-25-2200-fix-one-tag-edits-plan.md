---
title: Edit one tag without reading the whole job
type: fix
date: 2026-12-25
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-plan-bootstrap
execution: code
---

# Edit one tag without reading the whole job

## Goal Capsule

A click that removes, restores, rates, or swaps a tag answers in about a fifth of a second on a long document, down from two seconds.

## Product Contract

### Summary

The job file of a 300-page agreement holds 45 MB and 5,945 tags. One click parses the file twice and writes all of it again, to change one tag.

### Requirements

- R1. An edit parses only the tags it reads or changes.
- R2. The saved file equals, byte for byte, the file a full save writes.
- R3. Review sets keep their checks and their full save, because each edit there counts a revision of the whole job.
- R4. A file in another layout, a job with no tags, and a job with an unsaved post-job state take the full path.
- R5. An edit and a pipeline save still never lose each other's change.

## Planning Contract

- KTD1. `job_json.TagTexts` cuts the tag list into one text per tag. It works on bytes, and parses the job without its result.
- KTD2. `JobStore.update_tags(job_id, pick, mutate)` holds the job lock, parses the picked tags, runs the same `mutate` as before, and puts the changed texts back.
- KTD3. `pick` finds tags by text. It may pick too many, and `mutate` still decides. It must not pick too few.
- KTD4. The routes ask the store once. A review set comes back unchanged, and the route then takes the existing review path.

## Implementation Units

- U1. `backend/app/storage/job_json.py`, `backend/app/storage/job_store.py`: the partial read and write.
- U2. `backend/app/api/routes/enrich.py`, `backend/app/api/routes/feedback.py`: reject, restore, bulk reject, promote, cascade, and rate.

## Verification Contract

- Every edit leaves the same bytes as `update` does, on tags whose text looks like job structure.
- An edit parses no more tags than it picks.
- Before and after times come from the running app on the 45 MB job.

## Definition of Done

- The full suite passes on the pushed commit, browser tests included.
