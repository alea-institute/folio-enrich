---
title: Keep unlinked JSON-LD annotation bodies distinct - Plan
type: fix
date: 2026-12-10
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-plan-bootstrap
execution: code
---

# Keep unlinked JSON-LD annotation bodies distinct - Plan

## Goal Capsule

JSON-LD consumers can keep each unlinked annotation body as a distinct anonymous resource. The worker delivers a local commit and verification evidence. The orchestrator owns publication and CI.

## Product Contract

### Summary

Omit the body identifier for annotations without an ontology IRI.

### Problem Frame

The JSON-LD exporter emits an empty `@id` for each unlinked body. Resolving those identifiers against a base IRI can collapse multiple bodies into the same resource.

### Requirements

- R1. Omit `@id` for each unlinked body and preserve its preferred label.
- R2. Emit the original ontology IRI and preferred label for a linked body. Preserve the export envelope and other fields.

## Planning Contract

### Key Technical Decisions

- KTD1. Feed missing and empty IRIs to the body builder's existing `None` filter. Keep populated IRIs verbatim and use the existing label fallback.

## Implementation Units

### U1. Omit identifiers for unlinked bodies

**Requirements** R1 and R2.

**Files** `backend/tests/test_tier1_exports.py` and `backend/app/services/export/jsonld_exporter.py`.

**Execution note** Add the regression and observe its failure against the unchanged exporter before implementing KTD1.

**Test scenarios**

- Export one job with two unlinked annotations with different labels and one annotation linked to a valid FOLIO concept. Exercise both an omitted IRI and an explicit empty string. Verify all labels, absence of the `@id` key in each unlinked body, and the linked body's exact IRI.
- Run the existing JSON-LD test to check the context and linked annotation output.

## Verification Contract

Run `python -m pytest --noconftest tests/test_tier1_exports.py -k jsonld` from `backend/` using the installed backend interpreter and local `folio-propositions` source on `PYTHONPATH`. Rerun the focused export tests serially before committing. CI runs the documented default suite.

## Definition of Done

The regression fails against the original exporter and passes after the fix. The commit contains the plan, test, and annotation body change. Record exact test commands, results, and the commit SHA in the worker report.
