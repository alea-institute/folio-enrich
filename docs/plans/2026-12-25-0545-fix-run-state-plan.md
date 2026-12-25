---
title: Keep each run separate and recoverable
type: fix
date: 2026-12-25
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-plan-bootstrap
execution: code
---

# Keep each run separate and recoverable

## Goal Capsule

A run shows only its own document, survives a page reload, and ends with a clear status.

## Product Contract

### Summary

At `47b8e89`, a second run in the same tab highlights the first document's people and properties over the new text. A reload during a run shows the previous document and loses the running job. Clear leaves the Individuals and Properties tabs filled and, during a run, leaves the Enrich button disabled for good. A very long result cannot be stored for a reload, so the older document returns. Several server failures end in silence.

### Requirements

- R1. A new run starts with empty results, tabs, log, and document-type banner.
- R2. A reload during a run reconnects to that run. Clear, or opening another job or demo, stops following it.
- R3. Clear empties every tab and always leaves the Enrich button usable.
- R4. A result too long for browser storage loads from the server after a reload.
- R5. A finished run whose results fail to load keeps asking. A missing job and a lost connection each say so.
- R6. A late answer never replaces newer content.

## Planning Contract

### Key Technical Decisions

- KTD1. Store the running job ID in session storage. Rejected: putting it in the URL, which would change what a shared or bookmarked address opens.
- KTD2. Reconnect through the existing event stream, which replays a job from its start. Rejected: polling only, which would drop live progress.
- KTD3. Clear the previous results after the server accepts the new run, not before. Rejected: clearing at the click, which would lose the results when a submission fails.
- KTD4. Count the five-minute limit from the server's last answer. Rejected: a limit on the whole run, which reported long documents as timed out while they were still running.
- KTD5. One polling request at a time. Rejected: numbering requests and dropping old answers, which needs more state for the same result.

## Implementation Units

### U1. Run and reload state

**Files** `frontend/index.html`.

### U2. Browser coverage

**Files** `backend/tests/browser/page_harness.cjs`, `backend/tests/browser/run_state.cjs`, `backend/tests/browser_support.py`, `backend/tests/test_run_state_browser.py`, and `backend/tests/test_sweep_u8_frontend.py`.

**Execution note** Write the scenarios first and confirm they fail on the base.

**Test scenarios** A second run, a reload during a run with and without stored text, Clear and a demo during a run, every tab after Clear, a failed and a late result load, slow polling answers, a missing job, a lost connection, and a result too long to store.

## Verification Contract

```bash
cd backend
uv run --no-sync python -m pytest tests/test_run_state_browser.py -q
uv run --no-sync python -m pytest tests/ -q -n 4 -p no:cacheprovider
```

## Definition of Done

Every new scenario fails on the base and passes with the fix. The full suite passes with no skipped browser scenario.
