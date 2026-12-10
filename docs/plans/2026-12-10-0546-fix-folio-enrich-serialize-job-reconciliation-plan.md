---
title: Preserve fresh saves during stale job reconciliation
type: fix
date: 2026-12-10
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-plan-bootstrap
execution: code
---

# Preserve fresh saves during stale job reconciliation

## Goal Capsule

A stale-job scan preserves a refresh, completion, or deletion that reaches storage first. A failed disk replacement leaves the previous job readable. The worker implements and verifies the fix locally, then hands the commits to the orchestrator.

## Product Contract

### Summary

Coordinate stale-job reconciliation with other mutations of the same job file and publish reconciliation updates atomically.

### Problem Frame

The active count scans headers on a worker thread. It rereads status for a stale candidate, but a newer timestamp can still be overwritten. Both stale and startup reconciliation write directly into the live file.

### Requirements

- R1. Recheck current status and effective timestamp before marking a job stale. Preserve a refresh, completion, or deletion that wins the race.
- R2. Publish startup and stale reconciliation through the same atomic replacement as normal saves.
- R3. Keep cached header reads for unchanged jobs in the active-count scan.

## Planning Contract

- KTD1. Use a process-wide lock per job path so store instances and the scan thread share the same coordination. Hold it across the reread and publication, and use it for explicit deletion and retention cleanup.
- KTD2. Keep the header as a candidate filter. Read the full record only for candidates that need rechecking and update its existing JSON fields so older and extra fields survive.
- KTD3. Stage a sibling temporary file and remove it if publication fails.

## Implementation Units

### U1. Cover and serialize stale-job reconciliation

**Goal and requirements** R1–R3. **Dependencies** None.

**Files** `backend/app/storage/job_store.py`, `backend/tests/test_job_store_atomic_reconciliation.py`, and the existing retention tests.

**Approach** Add the regression cases first. Exercise the synchronous scan entry point with temporary job files and a save or deletion between the header read and the mutation. Extract the atomic publisher from normal saves and hold the job lock from reread through publication.

**Test scenarios**

- A refresh remains in progress and contributes to the active count. A completed or deleted job stays completed or absent.
- A genuinely stale job becomes failed, and a repeat scan of an unchanged fresh job uses its cached header.
- A failed atomic replace leaves the original JSON readable and removes the staging file in both reconciliation paths. A retry can publish successfully.

**Verification** The focused scan and cleanup gate passes and full-suite failures are compared against the original checkout base.

## Verification Contract

Run the requested `atomic_reconciliation` and `cleanup_expired` selection, then the documented backend pytest suite with its default marker selection and the pinned folio-propositions v0.4.0 source. Reuse the installed interpreter read-only. Browser verification runs on the host.

## Definition of Done

Record the test-first evidence, default-suite results, base comparison, and host commands. Commit the plan, implementation, and regression tests locally and leave the worker report untracked.
