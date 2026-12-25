---
title: Say when a finished run is incomplete
type: fix
date: 2026-12-25
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-plan-bootstrap
execution: code
---

# Say when a finished run is incomplete

## Goal Capsule

A reader can tell a document with little in it from a run that lost work.

## Product Contract

### Summary

A failed step does not fail the job. The page then says "Completed" in green, even when every model request failed. PR #109 records each loss in `metadata.stage_failures`, and nothing on the page shows it.

### Requirements

- R1. A finished job with recorded failures shows a notice near the status, and a way to the details.
- R2. The notice survives a reload, and leaves with the results it describes.
- R3. A job without recorded failures shows nothing new.

## Planning Contract

### Key Technical Decisions

- KTD1. Keep the status "Completed". The results are usable. Rejected: a "partial" status, which #109 also rejected.
- KTD2. Point to the activity log, which already lists each failure. Rejected: listing failures in the notice, since stage names mean little to most readers.

## Implementation Units

### U1. Notice

**Files** `frontend/index.html`, `backend/tests/browser/incomplete_run.cjs`, `backend/tests/test_incomplete_run_browser.py`.

**Execution note** Write the scenarios first and confirm they fail on the base.

## Verification Contract

```bash
cd backend
python -m pytest tests/test_incomplete_run_browser.py -q
python -m pytest tests/ -q -n 4 -p no:cacheprovider
```

## Definition of Done

The scenarios fail on the base and pass here. The full suite passes. The notice reads well at desktop and phone widths, in light and dark themes.
