---
title: Preserve declared encodings in EML uploads - Plan
type: fix
date: 2026-12-10
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-plan-bootstrap
execution: code
---

# Preserve declared encodings in EML uploads - Plan

## Goal Capsule

Preserve accented characters and other text encoded in the charset declared by an uploaded email. Deliver local commits and an offline verification receipt for the orchestrator.

## Product Contract

### Summary

Let the MIME parser decode the original EML bytes.

### Problem Frame

On `origin/main` at `ef731f4`, the EML upload path converts base64-decoded bytes to UTF-8 with replacement before MIME parsing. A literal Windows-1252 byte in a body can be lost before the parser sees its charset.

### Requirements

- R1. Preserve the declared charset of an 8-bit EML upload.
- R2. Preserve MIME header decoding, quoted-printable body decoding, plain-text preference, and HTML fallback.
- R3. Continue parsing pasted email as a string.

## Planning Contract

### Key Technical Decisions

- KTD1. Keep strict base64 recognition in `backend/app/services/ingestion/email_ingestor.py`. Give recognized uploads to `email.message_from_bytes` and direct text to `email.message_from_string`, using the default policy for both. Keep the shared header and body extraction.

## Implementation Units

### U1. Preserve source bytes through MIME parsing

**Covers** R1–R3 and KTD1.

**Files** `backend/tests/test_email_ingestion.py` and `backend/app/services/ingestion/email_ingestor.py`.

**Execution note** Add the synthetic regressions and observe the charset failure before editing the ingestor. Test through the registered email ingestor.

**Test scenarios**

- Base64-encoded EML with an 8-bit Windows-1252 body and a MIME-encoded subject preserves the accented body and subject.
- A quoted-printable multipart email decodes and selects its plain-text body. The HTML body supplies the text when it is the only body alternative.
- A direct EML string preserves its headers and body.

## Verification Contract

Run `python -m pytest tests/test_email_ingestion.py` and the README default suite, `python -m pytest tests/ -q -n 2 -ra -p no:cacheprovider`, with the existing backend venv and an archive of the local `folio-propositions` v0.4.0 tag on the import path. Run the available default suite before each commit. Compare failures on the reviewed base under the same conditions and record the browser invocation for the host.

## Definition of Done

The Windows-1252 regression fails before the fix and passes afterward. The EML and MSG tests pass, the offline default suite has no new failures, and the worker report records commits, test results, and pending host checks.
