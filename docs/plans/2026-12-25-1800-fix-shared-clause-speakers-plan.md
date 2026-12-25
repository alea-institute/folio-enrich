---
title: Record both speakers who share one clause
type: fix
date: 2026-12-25
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-plan-bootstrap
execution: code
---

# Record both speakers who share one clause

## Goal Capsule

Each side's position reaches the record.

## Product Contract

### Summary

Lawyers write "Plaintiff alleges, and defendant denies, that the brakes failed." The parser gives the clause to one verb, so the extractor recorded one speaker, and sometimes the wrong one.

### Requirements

- R1. Both speakers get a proposition.
- R2. A denial keeps its verb.
- R3. A verb with its own object, or one that stands alone, claims nothing.
- R4. Every existing proposition keeps its ID.
- R5. The benchmark scores do not fall.

## Planning Contract

### Key Technical Decisions

- KTD1. Read the words between the two verbs instead of the parse, which varies with each verb. Rejected: following conjunct links, which fail when the parser reads "disputes" as a noun.
- KTD2. Require both commas or neither. One comma means that the first verb is complete.
- KTD3. Add the role to the second ID only when two speakers share a span and type. Rejected: a role in every ID, which would detach saved annotations.

## Implementation Units

### U1. Extractor

**Files** `backend/app/services/proposition/extractor.py`, `lexicon.py`, `backend/tests/test_proposition_shared_clause.py`.

### U2. Stage

**Files** `backend/app/pipeline/stages/proposition_stage.py`, `backend/tests/test_proposition_shared_clause.py`.

**Execution note** Write the tests first and confirm they fail on the base.

## Verification Contract

```bash
cd backend
python -m pytest tests/test_proposition_shared_clause.py -q
python -m pytest tests/ -q -n 4 -p no:cacheprovider
```

## Definition of Done

The new tests fail on the base and pass here. The benchmark scores stay equal. The full suite passes.
