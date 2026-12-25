---
title: Draw a long document without freezing the page
type: fix
date: 2026-12-25
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-plan-bootstrap
execution: code
---

# Draw a long document without freezing the page

## Goal Capsule

A document of several hundred pages opens in about a second, and the page answers the user while results stream in.

## Product Contract

### Summary

At `47b8e89`, drawing the tagged text compares every segment with every tag, so the time grows with the square of the length. A 451,000-character document with 27,200 tags freezes the page for about ten seconds per draw. During a run, the page draws again at every frame that brings results, so a long document leaves no time for the user.

### Requirements

- R1. Drawing time grows in proportion to the document's length.
- R2. While results stream in, rebuilding uses a minority of the time. A single change is drawn at once.
- R3. The drawn text and tags stay identical.

## Planning Contract

### Key Technical Decisions

- KTD1. Walk the sorted tags once and keep the open ones. Rejected: drawing only the visible part of the document, which breaks browser search, printing, and jumps to a tag.
- KTD2. After a slow draw, rest for four times its cost. Rejected: a fixed delay, which slows short documents or fails long ones.

## Implementation Units

### U1. Drawing and scheduling

**Files** `frontend/index.html`.

### U2. Browser coverage

**Files** `backend/tests/browser/page_harness.cjs`, `backend/tests/browser/long_documents.cjs`, `backend/tests/browser_support.py`, and `backend/tests/test_long_documents_browser.py`.

**Execution note** Compare two document sizes on one machine instead of a fixed time limit, so a slow machine does not fail the test. The overlap scenario guards R3 and passes on the base.

**Test scenarios** Growth between one length and four times that length, the share of time spent rebuilding during a stream, one change after a pause, and nested and crossing tags.

## Verification Contract

```bash
cd backend
uv run --no-sync python -m pytest tests/test_long_documents_browser.py -q
uv run --no-sync python -m pytest tests/ -q -n 4 -p no:cacheprovider
```

Compare the drawn HTML of every bundled demo between the base and the branch.

## Definition of Done

The scenarios for R1 and R2 fail on the base. Every bundled demo draws identical HTML. The full suite passes with no skipped browser scenario.
