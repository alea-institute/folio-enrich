---
title: Preserve text in legacy RTF uploads
date: 2026-12-10
type: fix
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-plan-bootstrap
execution: code
---

## Goal Capsule

Preserve the characters and paragraph breaks readers expect when they upload a legacy RTF file. Decode the upload bytes using the RTF header before passing the source to the existing text extractor.

## Product Contract

### Problem Frame

At `07c0aaa`, the RTF ingestor decodes base64 uploads as UTF-8 with replacement. A Windows-1252 upload loses the accented character in “Café” before extraction.

### Requirements

- R1. Read the declared ANSI code page from the upload bytes and preserve literal legacy characters.
- R2. Preserve text represented by hexadecimal escapes and Unicode control words, including text separated by RTF paragraph breaks.
- R3. Keep direct RTF strings working and return already-extracted plain text with its original line breaks.

## Planning Contract

### Key Technical Decisions

- KTD1. Resolve the upload encoding from the leading RTF header control words. Use Windows-1252 when the header omits a code page, matching the existing parser's default for escapes. Match the parser's UTF-8 fallback for an unsupported declaration.
- KTD2. Keep `striprtf` responsible for RTF syntax, including escaped bytes and Unicode control words. Keep the registry as the test entry point so the regression proves the filename detection and ingestion path.
- KTD3. Join valid UTF-16 surrogate pairs in uploaded RTF extraction results so supplementary characters can be serialized as UTF-8. The installed parser emits the two code units separately.

## Implementation Units

### U1. Decode uploaded RTF before extraction

**Covers** R1–R3.

**Files** `backend/app/services/ingestion/rtf_ingestor.py` and `backend/tests/test_rtf_ingestion.py`.

**Execution note** Add and run the generated upload regressions before editing the ingestor.

**Test scenarios**

- Base64 RTF files with literal Windows-1252 bytes and a second declared Windows code page extract the original characters. An ANSI header without an explicit code page also preserves Windows-1252 text.
- Generated RTF with escaped legacy bytes, Unicode control words, and a paragraph break returns the intended text and newline. Include a supplementary character written as two signed Unicode control words.
- Direct RTF with literal Unicode still extracts correctly. Plain text with an RTF filename retains its line breaks through both automatic detection and an explicit RTF format.

## Verification Contract

Run `tests/test_rtf_ingestion.py` and the README's default backend suite with the installed venv and the local `folio-propositions` v0.4.0 source on the import path. Compare any full-suite failures against `07c0aaa` and record browser tests for host verification.

## Definition of Done

The new upload regressions reproduce the corruption before the fix and pass afterward. The default suite has no new failures, and the focused commits and verification results are available for review.
