---
topic: backend-drain
written_at: "2026-12-25"
branch: "claude/drain-1224-handoff"
---

# Handoff: backend defect drain

**Public path:** `docs/handoffs/2026-12-25-backend-drain.md`. There is no private companion.

## State

Twelve pull requests await review. Each starts from `47b8e89`, and nothing is merged or deployed. Merged together locally in the order below, they pass the backend suite (2,361 tests) and the NER regression check.

1. #118 NER regression check
2. #103 individual deduplication
3. #105 PDF text
4. #112 Word footnotes and tracked moves
5. #116 trademark extraction cost
6. #122 text extraction off the event loop
7. #120 XML export
8. #111 memos and emails
9. #104 offsets after `İ`
10. #109 failures visible on the job
11. #117 propositions in long documents
12. #108 triple links

## Constraints

- **Two import conflicts.** #109 conflicts with #104 in `branch_judge_stage.py`, and #108 conflicts with #117 in `proposition/extractor.py`. Keep both import lines each time.
- **Gold data is untouched.** The NER baseline records the two known misses as misses.
- **Synthetic files only.** The PDF, Word, and Outlook tests use generated input. Try one real file of each kind before release.

## Remaining, most valuable first

1. **Backup candidates in exports.** The RDF, JSON-LD, Elasticsearch, Neo4j, and JSON exports list backup concepts without marking them, so a consumer cannot tell them from the chosen concept. The fix changes export formats, so the owner decides.
2. **Individuals merged away during a live job.** The event stream announces additions but no removals. This needs a frontend change too.
3. **"Applicant" in the patent demo.** The deterministic pipeline misses it; the cause is unknown.
4. **Proposition citation edges.** They cite any named individual in the sentence, not only authorities. The owner decides.
5. **Trademark mentions** take in every word since the last punctuation.

## Next step

Review and merge in the order above, then retire this handoff.
