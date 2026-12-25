---
title: Keep saved tag edits on screen and after a reload
type: fix
date: 2026-12-25
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-plan-bootstrap
execution: code
---

# Keep saved tag edits on screen and after a reload

## Goal Capsule

An edit to an ordinary job stays visible once the server accepts it, survives a page reload, and reports a failure in words.

## Product Contract

### Summary

At `47b8e89`, the page holds up to three copies of a tag: the rendered copy, the job copy, and the reload cache. An edit changes one copy. A removed tag comes back after a reload, and a concept swap disappears at the next edit. Failed removals, swaps, ratings, and notes revert or vanish without a message.

### Requirements

- R1. A removal, restore, bulk removal, swap, cascade, rating, or note that the server accepts stays on screen through later edits and a reload.
- R2. A failed edit restores the previous display and says which edit failed.
- R3. A failed note keeps its text and is sent again at the next blur.
- R4. A note without a rating tells the user to choose one, because the server requires a rating.
- R5. Undoing a removal keeps the rating and note, which the server clears on restore.
- R6. A late answer never changes a different job. Review sets keep their own save path.

## Planning Contract

### Key Technical Decisions

- KTD1. One helper, `_editTags`, edits every copy of a tag. Rejected: merging the copies into one store, which would touch every render path.
- KTD2. A successful edit writes the existing reload cache. Rejected: fetching the job again at each reload, which breaks the offline restore that the cache provides.
- KTD3. A swap is repeated locally instead of downloading the whole job. Rejected: keeping the download, because its failure would report a saved swap as failed.
- KTD4. Late answers compare job IDs, not job objects, because the page re-fetches a finished job after four seconds.

## Implementation Units

### U1. Saved edits

**Files** `frontend/index.html`.

### U2. Browser coverage

**Files** `backend/tests/browser/page_harness.cjs`, `backend/tests/browser/saved_edits.cjs`, `backend/tests/browser_support.py`, and `backend/tests/test_saved_edits_browser.py`.

**Execution note** Write the scenarios first and confirm they fail on the base.

**Test scenarios** Reload after a removal, restore, swap, rating, and note. Dropped connections and server errors for every edit. A retried note, an unrated note, an undo, a late failure after Clear, and a re-fetch during a removal.

## Verification Contract

```bash
cd backend
uv run --no-sync python -m pytest tests/test_saved_edits_browser.py -q
uv run --no-sync python -m pytest tests/ -q -n 4 -p no:cacheprovider
```

## Definition of Done

Every new scenario fails on the base and passes with the fix. The full suite passes with no skipped browser scenario.
