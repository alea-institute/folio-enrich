---
title: Give every review tab a way out
type: fix
date: 2026-12-25
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-plan-bootstrap
execution: code
---

# Give every review tab a way out

## Goal Capsule

A reviewer can always leave an unsettled save and a running export, with a mouse or a keyboard.

## Product Contract

### Summary

At `47b8e89`, a tab that reloads during a save asks the server what happened to that save. If the server refuses to answer, the page says "Connection lost" and offers Reload. Reload asks the same question and gets the same refusal, so the tab stays blocked until it closes. Three ordinary events cause this: annotation access expires, the job is deleted, or review sets are turned off. During an export, the page also blocks the Tab key, so a keyboard user cannot reach Cancel export.

### Requirements

- R1. When the server refuses to settle a save, the page forgets the question, opens the job, and tells the reviewer to check the last tag.
- R2. When the answer may still come (no connection, a timeout, a rate limit, or a server error), the page keeps the question, as before.
- R3. When access has expired, the message offers the Annotation access button.
- R4. The Tab key works during an export. Cancelling returns focus to the control that started it.

## Planning Contract

### Key Technical Decisions

- KTD1. Treat every 4xx except 408 and 429 as a refusal. Rejected: a list of known codes, which would trap the tab again when the server adds one.
- KTD2. Say that the change may not be saved. Rejected: claiming either outcome, because the server gave neither.
- KTD3. Let Tab through whenever the page is busy. Rejected: only during an export, because moving focus changes nothing and every action stays blocked.

## Implementation Units

### U1. Settlement and export exits

**Files** `frontend/index.html`.

### U2. Browser coverage

**Files** `backend/tests/browser/page_harness.cjs`, `backend/tests/browser/review_exits.cjs`, `backend/tests/browser_support.py`, and `backend/tests/test_review_exits_browser.py`.

**Execution note** Write the scenarios first and confirm they fail on the base. The server-error scenario guards R2 and passes on the base.

**Test scenarios** Expired access, a deleted job, review sets turned off, a rate limit, a server error, and an export cancelled from the keyboard.

## Verification Contract

```bash
cd backend
uv run --no-sync python -m pytest tests/test_review_exits_browser.py tests/test_review_set_browser.py -q
uv run --no-sync python -m pytest tests/ -q -n 4 -p no:cacheprovider
```

## Definition of Done

The scenarios for R1, R3, and R4 fail on the base and pass with the fix. The full suite passes with no skipped browser scenario.
