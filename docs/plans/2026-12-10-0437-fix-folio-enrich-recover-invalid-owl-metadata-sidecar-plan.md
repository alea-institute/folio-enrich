---
title: Recover from Invalid FOLIO OWL Metadata - Plan
type: fix
date: 2026-12-10
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-plan-bootstrap
execution: code
---

# Recover from Invalid FOLIO OWL Metadata - Plan

## Goal Capsule

Keep FOLIO OWL status and freshness checks available when the local metadata sidecar is damaged. Deliver the fix and regression tests in the assigned worker branch for orchestrator review.

## Product Contract

### Problem Frame

On `origin/main` at `22b319ef`, the metadata reader raises on invalid UTF-8 and returns JSON arrays and scalars to callers expecting a dictionary. A non-string ETag can reach the legacy string repair during a freshness check.

### Requirements

- R1. Treat undecodable sidecars and non-object JSON like a missing sidecar.
- R2. Ignore non-string ETags while preserving other metadata fields. Keep the existing repair for legacy string ETags.
- R3. A freshness check with no usable ETag sends an unconditional HEAD. A successful refresh stores the response ETag for the next check.

## Planning Contract

- KTD1. Normalize metadata in `_load_metadata` so status, refresh, and other callers receive the same mapping and ETag semantics. Use the existing metadata writer and cache update path for recovery.

## Implementation Units

### U1. Recover from invalid sidecars

Update `backend/app/services/folio/owl_cache.py` and `backend/tests/test_owl_content_hash.py` for R1–R3. Write the regression first and run it against the original reader before editing the service.

Use the existing temporary cache and HTTP transport fixtures. Cover missing metadata, malformed JSON, invalid UTF-8, a JSON array, a JSON scalar, and an object with a non-string ETag. Check status with both OWL files present. Assert that the first HEAD omits `If-None-Match`, a successful refresh stores valid metadata, and a later probe sends the recovered ETag. Keep the existing legacy ETag cases in the focused run.

## Verification Contract

Run the focused file serially from `backend/` before committing, with `SCOUT_REPOS` set to the directory containing the main `folio-enrich` checkout. Use `scout_pytest "$SCOUT_REPOS/folio-enrich/backend/.venv/bin/python" --noconftest tests/test_owl_content_hash.py` when the scout helper is available. The tests stub HTTP, so a shell without the helper can use the installed interpreter directly.

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD" \
  "$SCOUT_REPOS/folio-enrich/backend/.venv/bin/python" -m pytest \
  -q -o addopts= -p no:cacheprovider --noconftest tests/test_owl_content_hash.py
```

The orchestrator owns the full suite.

## Definition of Done

The regression reproduces the defect before implementation and passes with the fix. The focused suite passes with the legacy ETag cases. The worker report records the test evidence and commit.
