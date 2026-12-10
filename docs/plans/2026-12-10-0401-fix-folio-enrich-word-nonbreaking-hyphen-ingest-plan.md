---
title: Preserve Word Nonbreaking Hyphens During Intake - Plan
type: fix
date: 2026-12-10
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-plan-bootstrap
execution: code
---

# Preserve Word Nonbreaking Hyphens During Intake - Plan

## Goal Capsule

Keep words joined by a nonbreaking hyphen intact when users import a Word document. Leave verified local commits for the orchestrator.

## Product Contract

### Summary

Read Word's explicit nonbreaking hyphens in body and table-cell paragraphs.

### Problem Frame

At base `e241a65`, the Word paragraph walker descends into unrecognized elements. The empty `w:noBreakHyphen` element contributes no text, so the word parts on either side are joined without a hyphen.

### Requirements

- R1. Emit U+2011 for each `w:noBreakHyphen` in text returned by `WordIngestor.ingest`.
- R2. Preserve paragraph boundaries, tabs, and explicit line breaks.

## Planning Contract

### Key Technical Decisions

- KTD1. Handle the element in `_para_text`, alongside tab and break handling. Body and table-cell paragraphs already share this walker.

## Implementation Units

### U1. Preserve Word's explicit nonbreaking hyphen

Covers R1 and R2 using KTD1. Extend `backend/tests/test_word_ingestor_no_path.py` before editing `backend/app/services/ingestion/word_ingestor.py`.

- Build an in-memory DOCX with `w:noBreakHyphen` between text runs in a body paragraph and in a table-cell paragraph.
- Assert the exact string returned by `WordIngestor.ingest`, including both U+2011 characters, paragraph separators, an inline tab, and a line break.
- Confirm the regression fails against the base walker, then passes with the new element handling.

## Verification Contract

Run the isolated Word ingestion tests with `--noconftest` and the documented default backend suite using the installed backend venv read-only. Run the available suite before every commit and compare failures under the same conditions against the base. Leave browser execution to the orchestrator.

## Definition of Done

The Word regression passes in both locations, default suite results are recorded with any base failures identified, and the untracked worker report names the commits and remaining host checks.
