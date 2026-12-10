---
title: Keep brat annotation labels within one record - Plan
type: fix
date: 2026-12-10
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-plan-bootstrap
execution: code
---

# Keep brat annotation labels within one record - Plan

## Goal Capsule

Keep exported brat annotations readable when an ontology label contains whitespace.

## Product Contract

### Summary

Normalize whitespace in brat entity types derived from concept branches, individuals, and property labels.

### Problem Frame

In `backend/app/services/export/brat_exporter.py`, these entity types replace ASCII spaces with underscores. A tab in a type adds a field delimiter. A carriage return or newline breaks the record.

### Requirements

- R1. Emit one physical record and one type token for each affected entity.
- R2. Preserve ordinary labels, existing label precedence and casing, span offsets, emitted span text, and attribute text.

## Planning Contract

### Key Technical Decisions

- KTD1. Apply one whitespace-to-underscore substitution at the entity type boundary. Replacing each whitespace character preserves the current mapping for ASCII spaces, including repeated spaces. Free-text fields retain their existing formatting.

## Implementation Units

### U1. Normalize entity types and verify record framing

**Requirements** R1, R2.

**Files** `backend/app/services/export/brat_exporter.py` and `backend/tests/test_tier2_exports.py`.

**Approach** Extend the existing brat tests first and confirm the controls break record framing on the base. Then normalize the selected type for concept, individual, and property entities.

**Test scenarios**

- Export entities with tabs, standalone carriage returns, and newlines in branch labels, individual fallback types, linked class labels, and property labels. Assert complete records with the expected type token, original offsets, and emitted text.
- Check an ordinary branch label and the existing attribute and span text formatting.

**Verification** Run `tests/test_tier2_exports.py` before and after the change.

## Verification Contract

Use the installed backend interpreter with this checkout and an archive of the pinned `folio-propositions` v0.4.0 tag on `PYTHONPATH`. Run the documented default suite with `python -m pytest tests/ -q -n 2 -ra -p no:cacheprovider --ignore-glob='tests/test_*_browser.py'` before committing. Compare failures against `07c0aaa` with the same prerequisites and leave browser execution to the host.

## Definition of Done

The tier-2 regression passes, default suite results and any base failures are recorded, and the commit contains only the plan, exporter change, and tests. Record pending host checks and the commit SHA in the worker report.
