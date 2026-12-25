---
title: Fail when a pipeline change loses a gold span
date: 2026-12-25
type: feat
artifact_contract: ce-unified-plan/v1
execution: code
---

## Goal Capsule

Turn the offline named-entity eval into a check that fails when any scored gold entry does worse than it did.

## Product Contract

### Problem Frame

At `47b8e89`, the eval compares the cross-validation flag OFF with the flag ON. A change that loses the same span in both arms leaves the delta at zero, so the eval passes. Its workflow also ignores pull requests that touch only pipeline code.

### Requirements

- R1. The check compares each scored entry, in each arm, with a committed baseline, and exits non-zero on any loss.
- R2. A miss that turns into a wrong label counts as a loss.
- R3. Gold edits are reported and never fail the check. The gold set and its policy stay the owner's.
- R4. Accepting a new state takes one explicit command.
- R5. Pull requests that touch the pipeline or its services run the check.
- R6. An ontology that fails to load is an error, never a regression.

## Planning Contract

### Key Technical Decisions

- KTD1. Compare per entry. Rejected: a floor on F1, which lets one gain hide one loss.
- KTD2. Keep the two known misses in the baseline as misses. Rejected: editing the gold, which belongs to the owner.
- KTD3. Load the current ontology, as the eval already does. An ontology release can therefore fail the check, and that signal is wanted. Rejected: committing an 18 MB snapshot.

## Implementation Units

- U1. `eval/baseline.py` and the runner's `--check` and `--update-baseline`. Covers R1–R4 and R6.
- U2. `eval/baselines/ner_deterministic.json`. Covers R1.
- U3. The eval test tier and `eval.yml`. Covers R5.

## Verification Contract

Offline unit tests cover the comparison and the exit status. The eval tier runs the real pipeline. A deliberate mutation of the pipeline must make the check exit 2.
