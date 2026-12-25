---
title: Fit the workspace on a phone and a small tablet
type: fix
date: 2026-12-25
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-plan-bootstrap
execution: code
---

# Fit the workspace on a phone and a small tablet

## Goal Capsule

A person with a phone can enter a document, read its tags, and review them without anything cut off.

## Product Contract

### Summary

At `47b8e89`, the page keeps two columns that need 750 pixels and lays out a 390-pixel phone at 825 pixels. The page cannot scroll sideways, so results sit out of reach and header chips overlap. With details open, three columns need 930 pixels and overflow a tablet too. Only the Propositions tab has phone rules.

### Requirements

- R1. At 390, 768, and 900 pixels, no tab, panel, or header control extends past the screen.
- R2. On a phone, input sits above results and one scroll moves both. Results come into view once, when a job opens.
- R3. On a phone, tapping a tag shows its popover. The Detail button opens the details as a sheet and closes it.
- R4. On a phone, the input panel collapses and returns by touch.
- R5. Wider screens keep their columns.

## Planning Contract

### Key Technical Decisions

- KTD1. Stack the existing panels with CSS. Rejected: a phone-only view with its own navigation, which is a redesign.
- KTD2. Scroll to results once per opened job. Rejected: placing results above input, which moves the page under a user who watches progress.
- KTD3. Do not open details when a user taps a tag in the text on a phone. Rejected: opening the sheet each time, which covers the tag, its popover, and the review queue.
- KTD4. Below 930 pixels, open details take the input panel's place. Rejected: three squeezed columns.

## Implementation Units

### U1. Layout

**Files** `frontend/index.html`.

### U2. Browser coverage

**Files** `backend/tests/browser/page_harness.cjs`, `backend/tests/browser/phone_layout.cjs`, `backend/tests/browser_support.py`, and `backend/tests/test_phone_layout_browser.py`.

**Execution note** Confirm that every phone and tablet scenario fails on the base. The desktop scenario guards R5 and passes on the base.

**Test scenarios** Every tab at three widths with and without details. A repeated render, a tapped tag, a collapsed input panel, and the desktop columns.

## Verification Contract

```bash
cd backend
uv run --no-sync python -m pytest tests/test_phone_layout_browser.py -q
uv run --no-sync python -m pytest tests/ -q -n 4 -p no:cacheprovider
```

## Definition of Done

The scenarios for R1 to R4 fail on the base. All scenarios and the full suite pass with no skipped browser scenario.
