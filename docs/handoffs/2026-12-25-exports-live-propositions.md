---
topic: exports-live-propositions
written_at: "2026-12-25"
branch: "claude/drain-1225-handoff"
---

# Handoff: exports, live progress, propositions, and trademarks

**Public path:** `docs/handoffs/2026-12-25-exports-live-propositions.md`. There is no private companion.

## State

All of this round is merged to `main`: #127 to #139, #141 to #143, and #147 to #149. Nothing is deployed. #147, #148, and #149 replace #140, #144, and #145, each with a proven fix. The merged tree passes the backend suite: 2,522 tests with the browser tests, apart from the two test flaws below.

| Area | Pull requests |
|---|---|
| Exports | #127 JSON-LD context, #128 Neo4j nodes, #129 RDF, #130 RAG chunks, #131 exports off the event loop, #139 IDs in JSON and JSONL |
| Live progress | #132 stream parsing, #133 tag edits during a run, #138 changed and removed items, #142 live jobs marked stale |
| Results page | #143 incomplete-run notice, #149 popovers on a phone |
| Propositions | #134 rulings credited to the court, #135 "even if" spans, #148 model quotes |
| Trademarks, sentences | #136 trademark names, #137 sentence ends at a blank line |
| Storage, feedback | #147 Windows file access, #141 second ratings and cleared notes |

## Constraints

- **No paid model ran.** Tests use the repository's fakes, so #148's effect on real answers is unmeasured.
- **No real Windows, phone, or Safari.** #147 has simulated tests only. Phone checks used Chromium emulation.
- **Two test flaws, both older than this round.** `test_demo_seed.py` fails if an earlier test in the same run started the app. `test_ordinary_excel_bytes_match_legacy_inference` compares files that hold a timestamp, so it can fail when the clock ticks between two writes.
- **One unexplained test failure.** The suite failed one test in one run on an earlier head of #139, and the log did not keep the test's name. Seven later runs of the same code passed, four of them under load. Expect a rare intermittent failure.

## Remaining: owner decisions

1. **Cancelling a job.** No route stops a running job. Clear leaves it running, and it holds its slot. A cancel would also stop the job for a second viewer.
2. **"Applicant" and "Examiner" in the patent demo.** The cause: a one-word alternative label scores 0.35, and a match found only by the entity ruler needs 0.60. Lowering the bar would admit other weak labels too.
3. **"Even if" spans.** #135 costs one exact match on the held-out gold opinion, because that entry includes the court's own view. Recall, precision, and F1 do not change.
4. **Trademarks.** "Amazon.com®" still yields "com®", and a mention can cross a blank line. Tests in #116 pin both.
5. **Propositions the patterns miss.** "We assume without deciding that…" yields nothing. "Plaintiff alleges, and defendant denies" records only the defendant.

## Next step

Decide the five items above, then retire this handoff.
