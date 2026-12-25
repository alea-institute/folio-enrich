---
title: Keep the server responsive while a large job loads
type: fix
date: 2026-12-25
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-plan-bootstrap
execution: code
---

# Keep the server responsive while a large job loads

## Goal Capsule

Opening, exporting, or tracing a large job never stalls every other request.

## Product Contract

### Summary

Loading a 62 MB job takes about 1 s and copying it for an export about 3.3 s. Both ran on the event loop, so every other request waited.

### Requirements

- R1. Reading a job for a response runs off the event loop.
- R2. A request that edits a job keeps its load, change, and save together.
- R3. Viewers of one unchanged job share one parse.
- R4. No response changes.

## Planning Contract

### Key Technical Decisions

- KTD1. Add a separate read path, `load_to_read`, instead of making `load` asynchronous. Edit routes depend on `load` never yielding; a yield there would lose one of two simultaneous edits.
- KTD2. Build the job's JSON in the worker thread. Rejected: a process pool, which would copy the whole job twice.
- KTD3. Export from the private copy the reader already holds. Rejected: the second deep copy.

## Implementation Units

### U1. Store

**Files** `backend/app/storage/job_store.py`, `backend/tests/test_job_reads_off_event_loop.py`.

### U2. Routes

**Files** `backend/app/api/routes/enrich.py`, `export.py`, `insights.py`, `review_sets.py`, `backend/tests/test_job_reads_off_event_loop.py`.

**Execution note** Write the tests first and confirm they fail on the base.

## Verification Contract

```bash
cd backend
python -m pytest tests/test_job_reads_off_event_loop.py -q
python -m pytest tests/ -q -n 4 -p no:cacheprovider
```

## Definition of Done

The new tests fail on the base and pass here. Saves and edits still run on the loop; the pull request says so. The full suite passes.
