---
title: Show what a completed job is missing
date: 2026-12-25
type: fix
artifact_contract: ce-unified-plan/v1
execution: code
---

## Goal Capsule

A reader must be able to tell a document with few concepts from a job whose provider failed.

## Product Contract

### Problem Frame

At `47b8e89`, a stage crash or a failed LLM request reaches only the server log. The job reports `completed`, and its activity log says "LLM extracted 0 concepts". Three related defects make an outage worse: a failed branch judgment marks its concept `rejected`; one malformed row discards its whole chunk; and three batches send every chunk at once, which invites the rate limits that cause failures.

### Requirements

- R1. Every swallowed stage or request failure appears in the job's metadata and its activity log.
- R2. The record names the error's type, never its message, because provider messages can quote request details.
- R3. A failed judgment leaves its concept as the pipeline resolved it.
- R4. A malformed row costs only itself.
- R5. Every per-chunk or per-concept batch keeps at most eight requests in flight.
- R6. A healthy job's output does not change.
- R7. The areas of law and the document-type check finish before the job reports `completed`, because the event stream closes on that status.

## Planning Contract

### Key Technical Decisions

- KTD1. Keep the status `completed` and add `metadata.stage_failures`. Rejected: a new "partial" status, which every client and export would have to learn.
- KTD2. Write to the activity log too, because the interface already shows it. This needs no frontend change.
- KTD3. Collect errors through a list passed to each batch. Rejected: raising after the batch, which would drop the chunks that succeeded.
- KTD4. Replace the orchestrator's seven copies of the stage wrapper with one method, so each records failure the same way.

## Implementation Units

- U1. `pipeline/failures.py` and `llm/batch.py`: recording, bounded gathering, and row reading. Covers R1, R2, R4, and R5.
- U2. The concept, individual, property, and branch-judge batches use them. Covers R3–R5.
- U3. The stages and the orchestrator record failures. Covers R1, R6, and R7.

## Verification Contract

`tests/test_partial_failure_visibility.py` covers each requirement with fake providers. Run the full backend suite.
