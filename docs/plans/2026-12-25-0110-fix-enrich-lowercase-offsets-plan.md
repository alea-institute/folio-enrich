---
title: Keep match offsets valid after a dotted capital I
date: 2026-12-25
type: fix
artifact_contract: ce-unified-plan/v1
execution: code
---

## Goal Capsule

Every span must cover its own text, including in documents that contain `İ` (U+0130).

## Product Contract

### Problem Frame

At `47b8e89`, the matcher and the LLM identifiers search `text.lower()` and apply the offsets to the original. `İ` lowercases to two characters, so each one shifts every later span by one.

### Requirements

- R1. Lowercasing for lookup preserves length for every code point.
- R2. Text without `İ` matches exactly as before.
- R3. Concept, property, and individual spans cover the matched words.

## Planning Contract

### Key Technical Decisions

- KTD1. Fold `İ` to `i`, then lowercase. Rejected: an offset map, which costs memory on every document for one character.
- KTD2. Replace every lookup whose offset indexes the document. Rejected: the matcher alone, which leaves LLM spans wrong.

## Implementation Units

- U1. `matching/casefold.py`: the helper. Covers R1 and R2.
- U2. The matcher, both LLM identifiers, branch judging, and resolution call it. Covers R3.

## Verification Contract

`tests/test_offset_safe_lowercase.py` sweeps Unicode and checks each span. Run the full backend suite.
