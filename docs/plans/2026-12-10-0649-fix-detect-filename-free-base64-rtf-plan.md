---
title: Detect base64 RTF uploads without a filename - Plan
date: 2026-12-10
type: fix
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-plan-bootstrap
execution: code
---

# Detect base64 RTF uploads without a filename - Plan

## Goal Capsule

Extract readable text from base64 RTF uploads when the filename is missing or has an unrecognized extension. Reuse the registry's RTF predicate (KTD1).

## Product Contract

### Problem Frame

At `a887020`, the content-detection branch recognizes raw RTF but classifies base64 RTF as plain text. The ingest helper then returns the encoded payload as the document text.

### Requirements

- R1. Detect base64 RTF with a missing filename or unrecognized extension and extract its text.
- R2. Keep ordinary base64 strings and already-extracted text carrying an `.rtf` filename classified as plain text.

## Planning Contract

### Key Technical Decisions

- KTD1. Call `_is_rtf` from the existing content-detection branch. It recognizes both raw RTF and a strictly decoded base64 prefix with the RTF signature, and the filename branch already uses it.

## Implementation Units

### U1. Detect and ingest RTF by content

**Covers** R1 and R2.

**Files** `backend/app/services/ingestion/registry.py` and `backend/tests/test_rtf_ingestion.py`.

**Execution note** Add and run the regression tests before changing the detection branch.

**Test scenarios**

- Encode a short RTF document with a paragraph break and detect it with both a missing filename and an unrecognized extension. Pass the detected format to `ingest` and assert both lines of extracted text.
- Check that an ordinary base64 string stays plain text. Keep the existing case for already-extracted text with an `.rtf` filename and its line-break assertion.

## Verification Contract

Run `tests/test_rtf_ingestion.py` with the offline scout helper and the installed backend interpreter. Run the other direct registry test consumers serially in the focused gate before committing. Compare unexpected failures with the base and record the full documented backend gate for the orchestrator.

## Definition of Done

The new RTF cases fail against the original detector and pass after the change. The focused gate passes or has documented base failures. The plan and fix are committed locally, and the untracked worker report records verification.
