---
title: Carry ratings and notes into the downloads
type: feat
date: 2026-12-25
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-plan-bootstrap
execution: code
---

# Carry ratings and notes into the downloads

## Goal Capsule

A reviewer's rating, note, and removal reason leave the app with the tag they belong to.

## Product Contract

### Requirements

- R1. Every format with room for them carries the rating, the note, and the removal reason.
- R2. Existing fields and columns keep their names, order, and values. New ones come last.
- R3. A note cannot run as a spreadsheet formula, and cannot break a line-based format.
- R4. A review set gives the feedback of a tag's first concept, because each candidate has its own.

## Planning Contract

- KTD1. `base.review_fields` and `base.review_cells` decide what a tag carries. Each exporter only places it.
- KTD2. Record formats (JSON, JSON Lines, JSON-LD, XML, RDF, Elasticsearch, RAG) add a field only when a reviewer gave one.
- KTD3. Tables (CSV, Excel, Parquet, and the Neo4j relationships) always have the three columns, so their shape does not depend on the data.
- KTD4. brat gets one annotator note per tag, after every existing line.
- KTD5. The HTML page and the proposition downloads stay as they are. The page is a reading copy, and propositions have no ratings.

## Implementation Units

- U1. `backend/app/services/export/base.py`, and the eleven other exporters in that folder that list tags.

## Verification Contract

- Each format is exported with and without ratings. What is left after removing the new fields must be equal.

## Definition of Done

- The full suite passes on the pushed commit, browser tests included.
