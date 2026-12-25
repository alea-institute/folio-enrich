---
topic: exports-live-propositions
written_at: "2026-12-25"
branch: "claude/drain-1225-handoff"
---

# Handoff: exports, live progress, propositions, and trademarks

**Public path:** `docs/handoffs/2026-12-25-exports-live-propositions.md`. There is no private companion.

## State

Nineteen pull requests await review: #127 to #145. This round follows the two rounds in #121 and #123. Nothing is merged or deployed. Merged together locally in the order below, all 38 branches pass the backend suite (2,519 tests).

| Area | Pull requests |
|---|---|
| Exports | #127 JSON-LD context, #128 Neo4j nodes, #129 RDF, #130 RAG chunks, #131 exports off the event loop, #139 IDs in JSON and JSONL |
| Live progress | #132 stream parsing, #133 tag edits during a run, #138 changed and removed items, #142 live jobs marked stale |
| Results page | #143 incomplete-run notice, #145 popovers on a phone |
| Propositions | #134 rulings credited to the court, #135 "even if" spans, #144 model quotes |
| Trademarks, sentences | #136 trademark names, #137 sentence ends at a blank line |
| Storage, feedback | #140 Windows file access, #141 second ratings and cleared notes |

## Merge order

1. Merge the earlier rounds first: #118, #103, #124, #112, #116, #122, #120, #111, #104, #109, #117, #125, #106, #107, #110, #113, #114, #126, #119.
2. Merge #127, #128, #129, #130, #131, #132, #133, #138, #142, #140, #141, #139, #137, #136, #134, #135, #144, #143, #145.

#124, #125, and #126 replace #105, #108, and #115.

These depend on another pull request: #134, #135, and #144 on #117; #136 on #116; #138 on #132 and #107; #142 on #109; #143 on #107 and #109; #145 on #114.

## Constraints

- **Two import conflicts, both from the earlier rounds.** #109 conflicts with #104 in `branch_judge_stage.py`, and #125 conflicts with #117 in `proposition/extractor.py`. Keep both import lines each time.
- **No paid model ran.** Tests use the repository's fakes, so #144's effect on real answers is unmeasured.
- **No real Windows, phone, or Safari.** #140 has simulated tests only. Phone checks used Chromium emulation.

- **One unexplained test failure.** The suite failed one test in one run on an earlier head of #139, and the log did not keep the test's name. Seven later runs of the same code passed, four of them under load. Expect a rare intermittent failure.

## Remaining: owner decisions

1. **Cancelling a job.** No route stops a running job. Clear leaves it running, and it holds its slot. A cancel would also stop the job for a second viewer.
2. **"Applicant" and "Examiner" in the patent demo.** The cause: a one-word alternative label scores 0.35, and a match found only by the entity ruler needs 0.60. Lowering the bar would admit other weak labels too.
3. **"Even if" spans.** #135 costs one exact match on the held-out gold opinion, because that entry includes the court's own view. Recall, precision, and F1 do not change.
4. **Trademarks.** "Amazon.com®" still yields "com®", and a mention can cross a blank line. Tests in #116 pin both.
5. **Propositions the patterns miss.** "We assume without deciding that…" yields nothing. "Plaintiff alleges, and defendant denies" records only the defendant.

## Next step

Review and merge in the order above, then retire this handoff.
