---
title: Extract fallback-only Word text boxes
type: fix
date: 2026-12-10
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-plan-bootstrap
execution: code
---

# Extract fallback-only Word text boxes

## Goal Capsule

Recover text stored only in the VML fallback of a DOCX drawing. Keep one copy when Word stores the text box in both branches.

## Product Contract

### Summary

The paragraph walker at `2c36f92` excludes all paragraphs below `mc:Fallback`. A Word document loses its text-box text when the matching choice only contains a drawing.

### Requirements

- R1. Extract the host paragraph and its fallback text-box paragraph once each when no choice in the same `mc:AlternateContent` contains a text-box paragraph.
- R2. Preserve the single copy of text from a paired DrawingML and VML text box.

## Planning Contract

### Key Technical Decisions

- KTD1. Look for a paragraph under `w:txbxContent` in the owning `mc:AlternateContent` element's direct `mc:Choice` children. Apply fallback handling in the existing paragraph walker so nested text stays in document order.

## Implementation Units

### U1. Recover fallback-only text

**Files** `backend/tests/test_ingestion.py` and `backend/app/services/ingestion/word_ingestor.py`.

**Execution note** Add the in-memory regression and confirm the missing fallback assertion fails on the base before editing the ingestor.

**Test scenarios** Cover an empty DrawingML drawing with a VML fallback text box and assert both strings appear once. Keep the paired-branch and nested paragraph scenarios in the focused selection.

## Verification Contract

Run serially from `backend/` with the main checkout's installed interpreter and this worktree on `PYTHONPATH`.

```bash
REPOS="/home/damienriehl/Coding Projects"
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD" \
  "$REPOS/folio-enrich/backend/.venv/bin/python" -m pytest \
  -q --noconftest -p no:cacheprovider tests/test_ingestion.py -k WordNestedParagraphs
```

Repeat the focused gate with the regular conftest and source from the local `folio-propositions` v0.4.0 tag. The orchestrator runs the documented default suite on the host.

## Definition of Done

The new regression fails on the base and passes with the fix. Existing focused tests pass. Commit the plan, regression, and ingestor together and record test evidence and the pending host gate in the worker report.
