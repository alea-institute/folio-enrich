---
title: Preserve PDF Page Boundaries - Plan
type: fix
date: 2026-12-10
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-plan-bootstrap
execution: code
---

# Preserve PDF Page Boundaries - Plan

## Goal Capsule

- **Objective** PDF extraction returns readable text and matching paragraph elements with the original page numbers.
- **Means** Normalize each extracted page once (KTD1).
- **Execution** Deliver one local fix and its regression coverage on the assigned worker branch. The worker contract and repository instructions govern verification and handoff. The orchestrator owns delivery.

## Product Contract

### Summary

PDF text cleanup operates within each page. Both outputs use the same cleaned page content.

### Problem Frame

`PDFIngestor` builds elements from raw pages and then cleans the joined document text. Its numeric-line regex can consume the separators on either side of a page containing only a number, so the full text loses content that still appears in the elements. Repairs within a page can also leave the two outputs with different wording.

### Requirements

- R1. A standalone numeric page survives in the full text and in its page element.
- R2. A blank page contributes no elements. Elements from later pages retain their original page numbers.
- R3. Within-page wrap and hyphen repairs appear in both the full text and its paragraph elements.
- R4. The multi-page contract uses stubbed extraction and retains the in-memory pypdf smoke coverage.

## Planning Contract

### Key Technical Decisions

- KTD1. Apply the existing PDF normalization to each extracted page before using it for either output. This bounds the regexes to one page and avoids duplicate cleanup.
- KTD2. Preserve a page whose only content is a number even if extraction surrounds it with newlines. The numeric-line rule can identify a possible footer only when the page also contains other text.

### Assumptions

- Keep the existing double-newline join, including the separator contributed by an empty page, and the existing paragraph-level trimming for elements.

## Implementation Units

### U1. Align PDF document text and page elements

- **Requirements** R1 through R4.
- **Files** `backend/app/services/ingestion/pdf_ingestor.py` and `backend/tests/test_ingestion.py`.
- **Approach** Apply KTD1 in `PDFIngestor.ingest_with_elements` while retaining page numbers from the extractor. Cover KTD2 in the page normalizer.
- **Execution note** Add the stubbed cases to `TestPDFIngestor` and reproduce the mismatch before editing the ingestor.
- **Test scenarios** Stub `First`, `42`, and `second` as three pages and check the exact joined text and ordered page/text pairs. Repeat with newlines around `42`. Place an empty page between pages that exercise dehyphenation and soft-wrap repair. Assert the joined text and normalized paragraph text with their original page numbers. Keep the real in-memory PDF cases.
- **Verification** Run `TestPDFIngestor` after the fix and run the default backend suite before committing.

## Verification Contract

- Run the `TestPDFIngestor` class with the installed backend interpreter and `--noconftest` for focused proof.
- Run the default backend suite documented in `README.md` using the installed environment. Exclude browser test modules in the sandbox because their Playwright availability probe launches Chromium. Compare failures with the assigned base and record the browser command for the host.

## Definition of Done

- The regression cases fail on the old implementation and pass with the in-memory PDF cases after the fix.
- The default suite results and any base failures are recorded in the worker report. The diff contains the plan, PDF fix, and regression tests.
