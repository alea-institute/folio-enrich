---
title: Drop one document's tags before the next one opens
type: fix
date: 2026-12-25
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-plan-bootstrap
execution: code
---

# Drop one document's tags before the next one opens

## Goal Capsule

Everything on the page describes the document on the page.

## Product Contract

### Summary

The page keeps tag data, ratings, notes, and open panels in stores that outlive a document. Only "Clear" emptied some of them. A second demo, a history step, or a new run therefore kept the first document's concept panel, popover, and Insights, and "Remove all" counted tags from both.

### Requirements

- R1. A change of document closes the popover and resets the concept panel.
- R2. Counts, ratings, and notes cover only the current document.
- R3. A note still being typed saves to the document it describes.
- R4. Insights reload for the new document, and a late answer for the old one is ignored.

## Planning Contract

### Key Technical Decisions

- KTD1. Empty the stores in `setCurrentJobId`, the one place every change of document passes through. Rejected: a reset in each caller, which is how the gap arose.
- KTD2. Blur an open note field first, so its normal save runs under its own job. Rejected: a second save path.

## Implementation Units

### U1. Document change

**Files** `frontend/index.html`, `backend/tests/browser/stale_document.cjs`, `backend/tests/test_stale_document_browser.py`.

**Execution note** Write the scenarios first and confirm they fail on the base.

## Verification Contract

```bash
cd backend
python -m pytest tests/test_stale_document_browser.py -q
python -m pytest tests/ -q -n 4 -p no:cacheprovider
```

## Definition of Done

The scenarios fail on the base and pass here. The full suite passes.
