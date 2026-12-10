---
title: Align Chunk Offsets With Canonical Text - Plan
type: fix
date: 2026-12-10
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-plan-bootstrap
execution: code
---

# Align Chunk Offsets With Canonical Text - Plan

## Goal Capsule

Consumers can recover each chunk's exact text from the normalized document using its reported offsets. The worker will commit the plan and verified fix locally for the orchestrator.

## Product Contract

### Summary

Build chunks from the canonical document's sentence spans so paragraph breaks and repeated sentences retain their original positions.

### Problem Frame

The normalizer looks up each sentence in the source, then reconstructs chunks with spaces. It calculates subsequent starts from those reconstructed lengths. A paragraph break can therefore change the text inside a chunk and shift offsets in later chunks.

### Requirements

- R1. Each chunk's text equals the canonical text slice at its start and end offsets, with or without overlap.
- R2. Preserve the existing sentence splitter, whole-sentence overlap, sequential chunk indices, and emission of a single oversized sentence intact.

## Planning Contract

### Key Technical Decisions

- KTD1. Reuse the forward-search spans from `build_sentence_index`. Assemble each chunk from the first sentence's start through the last sentence's end. Governs R1.
- KTD2. Measure chunk length and retained overlap in source characters, including separators within each span. Carry the longest whole-sentence suffix that fits the overlap budget when a new chunk starts. Governs R1 and R2.

## Implementation Units

### U1. Build chunks from source spans

**Goal** Keep chunk text, offsets, and sentence boundaries aligned.

**Covers** R1, R2, KTD1, and KTD2.

**Files** `backend/app/services/normalization/normalizer.py` and `backend/tests/test_normalization.py`.

**Execution note** Add the regression cases and reproduce the offset failures on the unchanged production code before editing the normalizer.

**Approach** Replace the chunker's duplicate sentence lookup and reconstructed text with indexed spans. Preserve the short-document path.

**Test scenarios**

- Chunk a document with a paragraph break and two identical sentences. With zero overlap, check that the next chunk starts at the later occurrence.
- Enable overlap on the same input. Check both repeated sentence positions and verify the source slice for each chunk.
- Choose a chunk budget where the paragraph break determines whether a sentence fits.
- Check that a sentence longer than the chunk limit is emitted in full with its source offsets.

**Verification** The new offset checks pass, and the existing tests still cover sentence splitting and the normalization entry point.

## Verification Contract

Run the normalization and pricing tests serially from `backend/` with the installed backend interpreter and this worktree on `PYTHONPATH`. Compare focused failures with the base. The orchestrator owns the documented full suite.

## Definition of Done

The focused gate passes, the plan and fix are committed locally, and the untracked worker report records the test evidence and pending host gate.
