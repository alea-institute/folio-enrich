---
title: Tag a concept whose name wraps onto the next line
type: fix
date: 2026-12-25
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-plan-bootstrap
execution: code
---

# Tag a concept whose name wraps onto the next line

## Goal Capsule

A document keeps its tags wherever its lines break.

## Product Contract

### Summary

PDFs, emails, and text files break lines at the page width. The matchers compare literal spaces, so a name that broke across two lines matched nothing. A 72-column copy of a test document lost four of eight concepts.

### Requirements

- R1. A name that wraps matches as if it sat on one line.
- R2. Offsets still index the document's own text.
- R3. Neighboring table cells, headings, and paragraphs do not join.
- R4. The repository's evaluation scores do not fall.

## Planning Contract

### Key Technical Decisions

- KTD1. Match against a copy of equal length whose wrapped breaks are spaces. Rejected: rewriting the document text, which would change every stored offset and lose the layout.
- KTD2. Call a break wrapped when the next line starts in lower case or the line above holds 40 characters. Rejected: joining every single break, which would join short table cells.
- KTD3. Leave spaCy's named entities on the original text, because its scores are measured there.

## Implementation Units

### U1. Line joining

**Files** `backend/app/services/matching/linewrap.py`, `backend/tests/test_wrapped_labels.py`.

### U2. Matchers

**Files** `backend/app/services/matching/aho_corasick.py`, `backend/app/pipeline/stages/entity_ruler_stage.py`, `resolution_stage.py`, `branch_judge_stage.py`, `backend/tests/test_wrapped_labels.py`.

**Execution note** Write the tests first and confirm they fail on the base.

## Verification Contract

```bash
cd backend
python -m pytest tests/test_wrapped_labels.py -q
python -m pytest tests/ -q -n 4 -p no:cacheprovider
```

## Definition of Done

The new tests fail on the base and pass here. The gold set scores the same, and scores higher when wrapped at 72 columns. The full suite passes.
