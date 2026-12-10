---
title: Preserve Preformatted Blocks in HTML Ingestion
type: fix
date: 2026-12-10
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-plan-bootstrap
execution: code
---

# Preserve Preformatted Blocks in HTML Ingestion

## Goal Capsule

Keep indentation and interior blank lines in HTML document text, with the same output from both ingestion entry points.

## Product Contract

### Summary

Preserve whitespace inside `<pre>` while applying the existing cleanup to surrounding paragraphs.

### Problem Frame

At local `origin/main` (`09877c2`), the HTML extractor skips whitespace collapse inside `<pre>`. The final line cleanup still strips indentation and drops blank lines.

### Requirements

- R1. Preserve indentation and interior blank lines across inline syntax markup in a preformatted block.
- R2. Return identical document text from `ingest` and `ingest_with_elements` and retain the existing cleanup for neighboring paragraphs.

## Planning Contract

### Key Technical Decisions

- KTD1. Assemble preformatted lines at block boundaries in the existing extractor. Reuse the same DOM traversal and apply ordinary line cleanup to the surrounding text. Retain the extractor's newline convention and its existing structured element types.

## Implementation Units

### U1. Preserve preformatted whitespace in the shared extractor

**Covers** R1–R2 and KTD1.

**Files** `backend/tests/test_html_ingestion.py` and `backend/app/services/ingestion/html_ingestor.py`.

**Execution note** Add the regression and reproduce the whitespace loss against the base extractor before editing it.

**Test scenarios**

- Place indented text, an empty line, and syntax markup inside `<pre>`, between ordinary paragraphs with collapsible whitespace. Assert the complete document text from both entry points and the cleaned paragraph elements.
- Rerun existing tests for inline word boundaries, structural breaks, and HTML email through the shared extractor.

## Verification Contract

Run the HTML ingestion file serially with the read-only installed backend interpreter, then run focused ingestion tests that import the shared extractor or its registry. The orchestrator runs the README default suite on the final commit.

## Definition of Done

The regression fails against the base extractor and passes with the fix. Focused results, any base failures, and the remaining host gate are recorded in the untracked worker report.
