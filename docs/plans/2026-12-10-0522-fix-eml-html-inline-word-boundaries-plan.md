---
title: Preserve Inline Words in HTML Email - Plan
type: fix
date: 2026-12-10
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-plan-bootstrap
execution: code
---

# Preserve Inline Words in HTML Email - Plan

## Goal Capsule

Keep words and line breaks readable when importing HTML email. Deliver one implementation unit with local commits and focused test evidence for the orchestrator.

## Product Contract

### Summary

Apply the standalone HTML ingestor's text rules when EML selects an HTML body.

### Problem Frame

The EML extractor inserts a newline between HTML text nodes, so `Long<em>word</em>` comes out on two lines. The standalone HTML ingestor already joins these fragments and preserves explicit line breaks.

### Requirements

- R1. Join word fragments across inline elements, preserve explicit spaces around styled phrases, and retain line breaks from HTML markup.
- R2. Preserve the formatted email headers, declared MIME charset, and preference for a plain-text body when the email supplies both alternatives.

## Planning Contract

### Key Technical Decisions

- KTD1. Expose a text-only entry point in the HTML ingestor module that shares HTML parsing, cleanup, and text traversal with standalone ingestion. Call it after MIME body selection and decoding so the email path needs no structured elements or additional decoding.

## Implementation Units

### U1. Share HTML text extraction with EML

**Covers** R1–R2 and KTD1.

**Files** `backend/app/services/ingestion/html_ingestor.py`, `backend/app/services/ingestion/email_ingestor.py`, and `backend/tests/test_email_ingestion.py`.

**Execution note** Add the ingestion assertions and observe the HTML regression before editing either ingestor.

**Test scenarios**

- Import a synthetic HTML-only EML with a mid-word element, a styled phrase surrounded by spaces, a `<br>`, and Windows-1252 text. Assert the complete extracted text, including the header block.
- Import a multipart EML with a distinct plain-text body and the same HTML. Assert that the header block and plain-text body supply the output.

## Verification Contract

Run `python -m pytest --noconftest tests/test_email_ingestion.py tests/test_html_ingestion.py` serially from `backend/` with the main checkout's venv and this worktree on `PYTHONPATH`. Record the base comparison and leave the full documented suite for the orchestrator.

## Definition of Done

The added HTML case fails before implementation and both cases pass afterward. The focused standalone HTML and email tests pass, and the worker report records the local commits and pending host verification.
