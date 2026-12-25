---
title: Show every change to a job while it runs
type: fix
date: 2026-12-25
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-plan-bootstrap
execution: code
---

# Show every change to a job while it runs

## Goal Capsule

Everyone who watches a running job sees what the job holds now.

## Product Contract

### Summary

The live stream sends each individual, property, proposition, and triple once. When a later stage merges, links, or drops one, the page keeps the old copy until the run ends. A tag whose concept changes without a change of state also stays stale, so one viewer's choice never reaches a second viewer.

### Requirements

- R1. A changed item reaches every viewer.
- R2. An item that leaves the job leaves the page.
- R3. An unchanged item is sent once.
- R4. Existing event names keep their meaning.

## Planning Contract

### Key Technical Decisions

- KTD1. Send a changed item again under its `*_added` event. The page already replaces an item with the same ID. Rejected: new `*_updated` events, which older pages would ignore.
- KTD2. Add `*_removed` events beside the existing `annotation_removed`.
- KTD3. Compare a tag by state, lineage length, and primary concept. Rejected: comparing whole tags, since their backup concepts make up most of a large job.

## Implementation Units

### U1. Stream

**Files** `backend/app/services/streaming/sse.py`, `backend/tests/test_live_changes.py`.

### U2. Page

**Files** `frontend/index.html`, `backend/tests/browser/live_changes.cjs`, `backend/tests/test_live_changes_browser.py`.

**Execution note** Write the tests first and confirm they fail on the base.

## Verification Contract

```bash
cd backend
python -m pytest tests/test_live_changes.py tests/test_live_changes_browser.py -q
python -m pytest tests/ -q -n 4 -p no:cacheprovider
```

## Definition of Done

The new tests fail on the base and pass here. The full suite passes. The screen is checked at desktop and phone widths.
