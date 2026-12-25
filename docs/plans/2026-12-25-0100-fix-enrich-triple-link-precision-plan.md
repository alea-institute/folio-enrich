---
title: Link triples only to the entities they name
date: 2026-12-25
type: fix
artifact_contract: ce-unified-plan/v1
execution: code
---

## Goal Capsule

Make each triple and proposition point at the individuals, concepts, and properties that its own words name, and keep that linking fast on long documents.

## Product Contract

### Problem Frame

At `47b8e89`, substring tests link the condition "if" to "Plaintiff" and "hold" to "withhold". An inflected verb ("granted") never matches its triple's lemma ("grant"). A property that does match links once per mention in the document, so links grow with the square of its length. Neo4j and every tabular export read those links.

### Requirements

- R1. A subject, object, or proposition sentence links an individual only on whole words.
- R2. A predicate links the property annotated on its own verb, whatever the inflection.
- R3. A predicate links each property at most once when only wording connects them.
- R4. Concept links require a real overlap of end-exclusive spans.
- R5. Linking stays near-linear in document length and keeps today's link order, because exports read the first IRI.

## Planning Contract

### Key Technical Decisions

- KTD1. Use spans first and wording second for properties. Rejected: lemmatizing property text, which adds a spaCy pass and still links every mention.
- KTD2. Share one whole-word helper between triples and propositions. Rejected: `\b` around the phrase, which fails for mentions that start or end with punctuation.
- KTD3. Index spans in fixed-width buckets. Rejected: an interval-tree dependency.

## Implementation Units

- U1. `matching/phrase.py`: whole-word containment. Covers R1 and R3.
- U2. `dependency_stage.py`: span and mention indexes. Covers R1–R5.
- U3. `proposition/extractor.py`: whole-word citation edges. Covers R1.

## Verification Contract

`tests/test_triple_link_precision.py` covers each requirement and fails on `main`. Run the full backend suite.
