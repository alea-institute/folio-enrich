---
title: Name the pages of a PDF that gave no text
type: fix
date: 2026-12-25
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-plan-bootstrap
execution: code
---

# Name the pages of a PDF that gave no text

## Goal Capsule

Nobody reads a partial result as a complete one.

## Product Contract

### Summary

A PDF with some scanned pages finished as if every page had been read. The user could not tell that a signature page or an exhibit was missing.

### Requirements

- R1. The job names each page that holds an image and gave no text.
- R2. A blank page gives no notice.
- R3. A document with no text at all still fails, as before.
- R4. `/enrich/extract` returns the same sentence, because the browser uploads a PDF through it.

## Planning Contract

### Key Technical Decisions

- KTD1. Tell a scan from a blank page by the image it holds. Rejected: a notice for every empty page.
- KTD2. Record the notice as an incomplete step, which the results page already shows. Rejected: a new job field, which nothing displays.
- KTD3. Return `notices` from `/enrich/extract` only when there are any. Rejected: an empty list in every reply, which would change it for each caller.

## Implementation Units

### U1. Notices from the PDF reader

**Files** `backend/app/services/ingestion/base.py`, `pdf_ingestor.py`, `registry.py`, `backend/tests/test_partly_scanned_pdf.py`.

### U2. The job and the extract route

**Files** `backend/app/pipeline/stages/ingestion_stage.py`, `backend/app/api/routes/enrich.py`, `backend/tests/test_partly_scanned_pdf.py`.

**Execution note** Write the tests first and confirm they fail on the base.

## Verification Contract

```bash
cd backend
python -m pytest tests/test_partly_scanned_pdf.py -q
python -m pytest tests/ -q -n 4 -p no:cacheprovider
```

## Definition of Done

The new tests fail on the base and pass here. The full suite passes. The frontend still has to show `notices`; that is a separate change.
