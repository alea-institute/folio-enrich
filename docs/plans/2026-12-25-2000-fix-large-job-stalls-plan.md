---
title: Keep the server responsive while a large job is read, saved, or edited
type: fix
date: 2026-12-25
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-plan-bootstrap
execution: code
---

# Keep the server responsive while a large job is read, saved, or edited

## Goal Capsule

No read, save, or edit of a large job stalls every other request for more than about a tenth of a second.

## Product Contract

### Summary

Reads already run in a worker thread, and still stall the server for up to a second, because one parser call holds the interpreter lock for the whole job. Saves and edits run on the event loop.

### Requirements

- R1. No single call reads or writes a whole job.
- R2. The file, the reply, and the loaded job stay exactly the same.
- R3. Saves and edits run off the event loop.
- R4. Two edits of one job, or an edit and a pipeline save, never lose each other's change.
- R5. A later save is never overwritten by an earlier one.

## Planning Contract

### Key Technical Decisions

- KTD1. Call Pydantic once for each tag, mention, triple, and metadata item. Rejected: a process pool, which would copy the job twice, and a new file format, which every stored job would need to migrate to.
- KTD2. Cut the file by its indentation, and fall back to one whole parse for any other layout.
- KTD3. Pause the garbage collector while a job is built. A full collection costs more than any one parse call.
- KTD4. An edit runs its load, change, and save as one step in a worker thread, under a lock for the job. Rejected: a load and a save with a wait between them, which loses one of two edits.
- KTD5. A pipeline save copies the job's lists on the event loop, which is quick, and writes that copy in the thread.

## Implementation Units

### U1. Pieces

**Files** `backend/app/storage/job_json.py`, `job_store.py`, `backend/app/api/routes/enrich.py`, `backend/tests/test_job_json_in_pieces.py`.

### U2. Saves and edits

A second pull request, on top of U1.

**Files** `backend/app/storage/job_store.py`, `backend/app/api/routes/enrich.py`, `feedback.py`, `backend/app/services/post_job/flow.py`, `backend/tests/test_job_writes_off_event_loop.py`.

**Execution note** Write the tests first and confirm they fail on the base.

## Verification Contract

```bash
cd backend
python -m pytest tests/test_job_json_in_pieces.py tests/test_job_writes_off_event_loop.py -q
python -m pytest tests/ -q -n 4 -p no:cacheprovider
```

## Definition of Done

The new tests fail on the base and pass here. The full suite passes.
