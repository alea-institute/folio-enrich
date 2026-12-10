---
title: Preserve the Active OWL Cache on Update Failure - Plan
type: fix
date: 2026-12-10
---

# Preserve the Active OWL Cache on Update Failure - Plan

## Goal Capsule

Keep the last good FOLIO OWL readable when an update cannot be written or published. The base at `07c0aaa` and `origin/main` at `ef731f4` remove the previous generation and move the active OWL before writing the replacement.

## Requirements

- R1. Write a changed download to a unique temporary file beside the cache and validate the staged XML before modifying either cache generation.
- R2. Atomically replace the active path. A staging or active publication failure preserves both prior generations and their freshness metadata.
- R3. A successful update makes the former active OWL available for rollback and advances freshness metadata. A byte-identical download retains the existing no-reload behavior.

## Implementation Units

- U1. Extend `backend/tests/test_owl_content_hash.py` using the temporary cache and HTTP transport fixtures. Inject a partial write failure, malformed staged XML, and publication failures at both cache paths. Check cache bytes, freshness metadata, and temporary-file cleanup. Extend the success case to check publication ordering and exercise the actual rollback. Run these regressions against the original code first.
- U2. Update `backend/app/services/folio/owl_cache.py`. After validating the staged file, prepare a temporary backup of the current OWL while leaving both cache paths readable. Replace the active path from the staged file, then promote the backup to the previous path. If backup promotion fails after active publication, restore the former active OWL with another atomic replacement. Clear temporary files and update freshness only after publication and backup promotion succeed.

## Verification Contract

Run the OWL cache and updater tests and the documented default backend suite against the pinned local `folio-propositions` v0.4.0 source. Run the default suite in serial chunks with `-n 0 -x -p no:cacheprovider` to stay within the worker memory cap. Record skips, deselections, peak memory, and any sandbox-dependent checks. The scoped tests use synthetic XML and need neither the ontology download nor a live browser.

## Definition of Done

The failure tests reproduce the defect on the base and pass with the fix. The success test demonstrates readable generations at the publication boundary, updated freshness afterward, and a working rollback.
