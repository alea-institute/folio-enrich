---
title: Keep literal document text during Markdown ingestion
date: 2026-12-10
type: fix
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-plan-bootstrap
execution: code
---

# Keep literal document text during Markdown ingestion

## Goal Capsule

Markdown uploads retain the text readers need to review or enrich. Use the installed Markdown parser at the ingestion boundary. Deliver the plan and verified fix as local commits for the orchestrator.

## Product Contract

### Summary

Extract readable plain text from Markdown while preserving literal identifiers, code, and document structure.

### Problem Frame

The regex substitutions in `backend/app/services/ingestion/markdown_ingestor.py` confuse literal characters with Markdown syntax. They can drop underscores and fence-body punctuation or leave an image marker in the extracted text.

### Requirements

- R1. Preserve identifier underscores and literal fenced code, including indentation and blank lines.
- R2. Return link labels and image alt text once, with readable line breaks between paragraphs and list items.
- R3. Preserve the plain-text output of ordinary headings and emphasis. Apply the change only to Markdown ingestion.

## Planning Contract

### Key Technical Decisions

- KTD1. Use the installed markdown-it-py CommonMark tokens. Inline text and code carry visible content, image children carry alt text, and fence tokens carry literal code.
- KTD2. Use block positions and line-break tokens to preserve readable whitespace without stripping code content. Keep raw HTML in Markdown as literal text by disabling HTML interpretation.

## Implementation Units

### U1. Render visible Markdown text

**Goal** — Satisfy R1–R3 at the ingestor and upload extraction boundaries.

**Files** — `backend/app/services/ingestion/markdown_ingestor.py` and `backend/tests/test_ingestion.py`.

**Approach** — Apply KTD1 and KTD2 in `MarkdownIngestor.ingest`. Exercise the existing `/enrich/extract` dispatch with a Markdown filename and assert its exact text and detected format.

**Execution note** — Run new assertions against the current ingestor before editing it.

**Test scenarios**

- Ingest a heading and emphasized text alongside identifiers, a nested-format link label, and image alt text. Compare the full plain-text result.
- Ingest fenced code containing a leading blank line, indentation, and Markdown-looking characters. Compare the literal output.
- Upload Markdown containing prose, list items, and fenced code. Assert exact extracted text, including its boundaries.

## Verification Contract

Run the Markdown and plain-text selection with the installed backend interpreter and the archived folio-propositions v0.4.0 source. Run the documented default backend suite within the offline worker's limits before each commit. Compare any failures against the branch base under the same configuration.

## Definition of Done

The tests demonstrate the previous extraction defects and pass with the fix. Record the local commits, test outcomes, and any host-only verification in the worker report.
