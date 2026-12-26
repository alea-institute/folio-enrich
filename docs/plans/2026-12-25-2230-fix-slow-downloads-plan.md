---
title: Make each large download start sooner
type: fix
date: 2026-12-25
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-plan-bootstrap
execution: code
---

# Make each large download start sooner

## Goal Capsule

A second download of a long document does not read the whole job again, and no exporter of ours does the same work twice.

## Product Contract

### Summary

Every download of a 45 MB job parses the file for about 0.6 seconds. The RAG export then compares 5,945 tags with every chunk, and the Excel export builds a new style for each colored cell.

### Requirements

- R1. Downloads of an unchanged job share one parse.
- R2. An edit, a save, or a deletion shows in the next download.
- R3. Every file stays the same, byte for byte.
- R4. The server holds at most one job for this, for at most a minute.

## Planning Contract

- KTD1. The export route reads the store's shared snapshot, which a changed file stamp replaces. It filters removed tags into new lists.
- KTD2. The store keeps the last downloaded snapshot for 60 seconds. One such job takes 125 to 200 MB.
- KTD3. The RAG export finds a chunk's items by position. The Excel export builds each color once.
- KTD4. The RDF and HTML exporters stay as they are. The rdflib library takes most of the RDF time, and an open pull request rewrites the HTML exporter.

## Implementation Units

- U1. `backend/app/storage/job_store.py`, `backend/app/api/routes/export.py`: the shared read.
- U2. `backend/app/services/export/rag_exporter.py`, `backend/app/services/export/excel_exporter.py`.

## Verification Contract

- Tests count the parses, the comparisons, and the styles.
- No exporter changes the job it gets.
- RAG and Excel output equals the output before the change on every stored test job.

## Definition of Done

- The full suite passes on the pushed commit, browser tests included.
