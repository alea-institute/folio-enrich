---
title: Preserve JSONL triple links - Plan
type: fix
date: 2026-12-10
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-plan-bootstrap
execution: code
---

# Preserve JSONL triple links - Plan

## Goal Capsule

Consumers of JSONL exports can recover the same ordered ontology links as consumers of JSON exports.

## Product Contract

### Summary

Include the subject, predicate, and object links in JSONL triple records and retain the existing fields.

### Problem Frame

On `origin/main` at `102156b2`, JSON records carry all three link collections, while JSONL exposes only whether any link exists. A JSONL consumer cannot recover the linked entities, labels, or confidence values.

### Requirements

- R1. Preserve each populated link collection using JSON's existing representation and original list order.
- R2. Keep the existing JSONL triple fields, including `record_type` and `has_folio_link`.
- R3. Keep each record on one physical line in a mixed export, including triples with embedded newlines.

## Planning Contract

### Key Technical Decisions

- KTD1. Share triple-link serialization between both exporters. Serialize each `TripleLink` through its model and omit empty collections as JSON does today. Governs R1.
- KTD2. Keep `has_folio_link` true when any of the three collections is populated, including for a Canon-only link. Governs R2.

## Implementation Units

### U1. Add triple link parity

**Requirements** R1–R3.

**Files**

- `backend/tests/test_jsonl_triple_links.py`
- `backend/app/services/export/base.py`
- `backend/app/services/export/json_exporter.py`
- `backend/app/services/export/jsonl_exporter.py`

**Approach** Start with synthetic jobs and call the exporters directly, following `backend/tests/test_export.py`. Confirm the parity assertions fail on the current exporter. Apply KTD1 and KTD2 using the shared export module.

**Test scenarios**

- Export a triple with multiple ordered links and compare its full normalized records across formats. Verify link payloads against the source, including labels and confidence.
- Export a triple whose only link is a Canon IRI and an unlinked triple. Check the exact link representation and the existing boolean for both.
- Export a mixed job with a multiline triple. Parse every physical line independently and check row order and round-tripped text.

## Verification Contract

Run the two-file acceptance selection without conftest and the documented default backend suite using the installed interpreter. Compare any default-suite failures against `origin/main` with the same environment. Leave browser execution to the host.

## Definition of Done

The synthetic tests prove R1–R3, the available default suite has no new failures, and the worker report records the commit and remaining host verification.
