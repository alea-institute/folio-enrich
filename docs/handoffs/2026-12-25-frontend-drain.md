---
topic: frontend-drain
written_at: "2026-12-25"
branch: "claude/drain-1224-frontend-handoff"
---

# Handoff: frontend review of 2026-12-25

This file is the whole handoff. There is no private companion.

## State

Six open pull requests fix defects found by walking the page in headless Chromium at phone, tablet, and desktop widths. Each has a plan in `docs/plans/`, browser scenarios, and a Decisions section.

| PR | Subject | Plan |
|---|---|---|
| #106 | Saved tag edits stay after a reload | `2026-12-25-0500-fix-saved-tag-edits-plan.md` |
| #107 | A page shows only its current run | `2026-12-25-0545-fix-run-state-plan.md` |
| #110 | Uploads and empty submissions get an answer | `2026-12-25-0645-fix-input-feedback-plan.md` |
| #113 | A review tab always has a way out | `2026-12-25-0730-fix-review-exits-plan.md` |
| #114 | The workspace fits a phone | `2026-12-25-0830-fix-phone-layout-plan.md` |
| #115 | A long document does not freeze the page | `2026-12-25-0915-fix-long-document-rendering-plan.md` |

## Constraints

- All six change `frontend/index.html`. A trial merge in the order above had no conflict.
- All six carry the same `backend/tests/browser/page_harness.cjs` and the same addition to `backend/tests/browser_support.py`. Keep them identical until the last one merges.
- CI skips browser tests, because it has no Playwright. A local run is the only browser evidence.
- Two suites at once overload a four-core machine, and `test_overlapping_verdict_writes_are_atomic_across_processes` then times out. Run them one after another.

## Next step

Review and merge in the order above, then run the full suite on `main` once with Chromium present.

## Left for later

1. **Show an incomplete run.** #109 records `metadata.stage_failures`. After it merges, the page should say near the status that part of the run failed, not only in the log.
2. **Delete a note on the server.** `POST /feedback` ignores an empty comment on an ordinary job, so a deleted note returns with the job. The backend must accept it first.
3. **Check a physical phone and Safari.** Only Chromium was tested.
