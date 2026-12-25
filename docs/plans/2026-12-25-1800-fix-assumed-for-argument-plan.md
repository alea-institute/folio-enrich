---
title: Read every phrase that assumes a point for argument
type: fix
date: 2026-12-25
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-plan-bootstrap
execution: code
---

# Read every phrase that assumes a point for argument

## Goal Capsule

A point the court assumes never reads as a point the court decided.

## Product Contract

### Summary

Five fixed strings marked an assumption. "We assume without deciding that" gave nothing, "even assuming that" gave an accepted ruling, and a second "even if" vanished or joined the first.

### Requirements

- R1. Every common qualifier after "assume" marks an assumption.
- R2. Each "even if" clause gets its own span.
- R3. An aside such as "as plaintiff contends" stays out of the span.
- R4. A plain "we assume that" stays as it was.
- R5. The benchmark scores do not fall.

## Planning Contract

### Key Technical Decisions

- KTD1. Read the words from "assume" to "that" against a closed list. Rejected: more fixed strings, since commas and verb forms multiply them.
- KTD2. Let the qualifier count even where the parser misses the clause marker. Palsgraf holds such a sentence.
- KTD3. Bound each "even if" clause by the parse and by the next marker.

## Implementation Units

### U1. Lexicon

**Files** `backend/app/services/proposition/lexicon.py`, `backend/tests/test_proposition_assumed.py`.

### U2. Extractor

**Files** `backend/app/services/proposition/extractor.py`, `backend/tests/test_proposition_assumed.py`.

**Execution note** Write the tests first and confirm they fail on the base.

## Verification Contract

```bash
cd backend
python -m pytest tests/test_proposition_assumed.py -q
python -m pytest tests/ -q -n 4 -p no:cacheprovider
```

## Definition of Done

The new tests fail on the base and pass here. The benchmark scores stay equal, and Palsgraf's output is unchanged. The full suite passes.
