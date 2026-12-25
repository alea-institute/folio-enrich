---
title: Say what happened to an upload or a pasted document
type: fix
date: 2026-12-25
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-plan-bootstrap
execution: code
---

# Say what happened to an upload or a pasted document

## Goal Capsule

Every upload and every press of Enrich gets a visible answer, and no upload loses the user's text.

## Product Contract

### Summary

At `47b8e89`, upload messages live in the text box placeholder, which stays hidden whenever the box holds text. A failed upload therefore looks like nothing happened, and the next run still carries the failed file's name. Pressing Enrich with an empty box does nothing. Two uploads race. A keyboard user cannot reach the upload box. A file dropped beside the box replaces the page.

### Requirements

- R1. An upload that is running, loaded, empty, unreadable, or failed says so beside the upload box, and assistive technology hears it.
- R2. A failed upload keeps the user's text and the name of the document that text came from.
- R3. The newest upload wins. Clear, a sample, or typing during an upload is never overwritten.
- R4. Enrich explains an empty box and waits for a running upload.
- R5. The upload box works with Tab, Enter, and Space, and accepts the same file twice.
- R6. A stray drop never replaces the page.
- R7. Text files saved by older Windows programs keep their quotation marks.
- R8. A rejected request shows the server's words, not `[object Object]`.

## Planning Contract

### Key Technical Decisions

- KTD1. One status line between the upload box and the text box. Rejected: a toast, which disappears before a user can read a long reason.
- KTD2. Keep the text box editable during an upload and refuse the late result if the text changed. Rejected: locking the box, which traps the user behind a slow file.
- KTD3. Refuse an unknown file by its content, not its extension. Rejected: an extension list, which would refuse plain text files with unusual names.
- KTD4. Read text as UTF-8, then as Windows-1252 when that fails. Rejected: asking the user for the encoding.

## Implementation Units

### U1. Upload and submit feedback

**Files** `frontend/index.html`.

### U2. Browser coverage

**Files** `backend/tests/browser/page_harness.cjs`, `backend/tests/browser/input_feedback.cjs`, `backend/tests/browser_support.py`, `backend/tests/test_input_feedback_browser.py`, and `backend/tests/test_sweep_u8_frontend.py`.

**Execution note** Confirm that every scenario fails on the base.

**Test scenarios** Failed, dropped, empty, unreadable, raced, cancelled, and repeated uploads. Typing or pressing Enrich during an upload. An empty submission and a rejected one. Keyboard access, stray and multiple drops, old text encodings, and an upload over a demo.

## Verification Contract

```bash
cd backend
uv run --no-sync python -m pytest tests/test_input_feedback_browser.py -q
uv run --no-sync python -m pytest tests/ -q -n 4 -p no:cacheprovider
```

## Definition of Done

Every new scenario fails on the base and passes with the fix. The full suite passes with no skipped browser scenario.
