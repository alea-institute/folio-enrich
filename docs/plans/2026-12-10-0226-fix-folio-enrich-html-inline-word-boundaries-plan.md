---
title: Preserve Inline Words in HTML Ingestion - Plan
type: fix
date: 2026-12-10
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-plan-bootstrap
execution: code
---

# Preserve Inline Words in HTML Ingestion - Plan

## Goal Capsule

Keep imported HTML readable in full text and structured elements. Finish with locally verified commits for the orchestrator to review.

## Product Contract

### Summary

Preserve word spacing, mid-word formatting, and adjacent punctuation when extracting text from HTML.

### Problem Frame

`HTMLIngestor` currently strips each text node while building elements and inserts a newline between nodes while building full text. A paragraph can lose word spacing in the structured output and split into fragments in the full text.

### Requirements

- R1. Preserve spaces around inline markup, join styled pieces of the same word, and keep punctuation next to linked text.
- R2. Preserve line boundaries between blocks and at explicit breaks. Keep heading hierarchy and element classification.
- R3. Continue removing script, style, and head content.

## Planning Contract

- KTD1. Use the same extraction logic for the whole document and each structured element. Read inline text in source order and use block tags and explicit breaks to supply line separators.
- KTD2. Collapse ordinary HTML whitespace within a line so source indentation and wrapping still read as a continuous sentence. Treat explicit nonbreaking spaces as text.

## Implementation Units

### U1. Preserve inline text and structural boundaries

Covers R1–R3. Add the regression assertions first in `backend/tests/test_html_ingestion.py`, then update `backend/app/services/ingestion/html_ingestor.py`.

- Assert exact full text and paragraph text for a spaced phrase with emphasis, a word split by styling, and a link followed by punctuation.
- Assert that wrapped source text reads as one line and that an explicit break separates lines within the same paragraph.
- Assert that headings and paragraphs remain separate and that heading text still determines the section path. Exercise nested block boundaries with adjacent text.
- Confirm head, script, and style content are absent from both outputs.

## Verification Contract

Run the isolated ingestion tests before and after the fix. Run the documented default backend suite with the installed environment before committing. Compare failures with the same gate at `origin/main` and record browser execution separately for the host.

## Definition of Done

The isolated tests pass, the backend gate has a base comparison for any failures, and the untracked worker report names the commits and any remaining host checks.
