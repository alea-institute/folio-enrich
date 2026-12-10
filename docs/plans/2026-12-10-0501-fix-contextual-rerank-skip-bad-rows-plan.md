---
title: Preserve Usable Contextual Rerank Scores - Plan
type: fix
date: 2026-12-10
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-plan-bootstrap
execution: code
---

# Preserve Usable Contextual Rerank Scores - Plan

## Goal Capsule

Resolved concepts receive their usable contextual scores even when a completion includes a damaged row. Deliver local commits on the assigned branch for orchestrator review. Stop if `origin/main` already meets the requirements.

## Product Contract

### Summary

Validate each contextual score row before adding it to the confidence blend.

### Problem Frame

On `origin/main` at `e0ae1e2`, one exception handler surrounds the parser loop. A malformed row can discard every score after it, and missing and non-finite scores can enter the blend.

### Requirements

- R1. Process every usable row in a JSON list or an object with a `scores` list. Retain support for Markdown-fenced responses.
- R2. Require string `concept_text` and `folio_iri` keys. Skip rows with missing, boolean, unconvertible, or non-finite scores. Clamp finite scores to the existing `[0.0, 1.0]` bounds.
- R3. Apply the existing confidence blend and lineage event for matched scores. Preserve the confidence and lineage of concepts with no usable matching score.

## Planning Contract

- KTD1. Keep JSON decoding separate from row validation in `_parse_scores`. Check keys and the raw score before float conversion. Catch conversion failures at the row so later rows still reach the blend. Preserve finite numeric strings because the current parser accepts them.

## Implementation Units

### U1. Validate rerank scores independently

- **Files** `backend/app/pipeline/stages/rerank_stage.py` and `backend/tests/test_rerank_stage.py`.
- **Coverage** R1–R3. Follow the existing `_make_job`, `_make_llm`, and settings-patch pattern to exercise `execute`.
- **Regression** Write the fake completion first. Place a damaged row between two valid rows and include a third resolved concept without a usable score. Verify both blends and their lineage events, plus the third concept's original confidence and lineage.
- **Parser cases** Exercise both response shapes, invalid key types, omitted scores, booleans, non-finite scores, and conversion failures. Keep finite-score clamping and Markdown coverage in the focused run.

## Verification Contract

Run the focused suite serially from `backend/` with the installed backend interpreter and this worktree on `PYTHONPATH`. Use the same command for the baseline, the regression before implementation, and the fix.

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD" \
  "$SCOUT_REPOS/folio-enrich/backend/.venv/bin/python" -m pytest \
  --noconftest -o asyncio_mode=auto -p no:cacheprovider tests/test_rerank_stage.py
```

CI owns the documented full suite. Record any worker failures and their base comparison.

## Definition of Done

The new regression fails on the base parser and passes after the fix. The focused suite passes before committing, and the untracked worker report records the commit and verification results.
