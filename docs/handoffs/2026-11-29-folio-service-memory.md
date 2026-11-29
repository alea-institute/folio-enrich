---
topic: folio-service-memory
session: "ddfa33ef-73ef-442f-8a6b-77ca38176934"
written_at: "2026-11-29T12:07:56.762Z"
head: "dffc0fd5a4e1988e281c27341a017119f709ea30"
worktree: "folio-enrich-owl-etag"
branch: "fix/owl-etag-daily-reload"
---

# Handoff: FOLIO service memory on the production host

**Plan:** `docs/plans/2026-11-29-1200-fix-folio-service-memory-plan.md`. Its measurements and findings are the source of truth.

## State

- **Branch.** `fix/owl-etag-daily-reload` (from `origin/main`): the ETag fix that stops the daily no-op ontology reload. A Codex worker implements it; the orchestrator verifies and ships it.
- **folio-mapper.** A local reproduction of its heap growth is running: startup baseline, candidate batches, then `malloc_trim`. The outcome picks between a malloc tuning fix and a retained-data fix.
- **Host config.** The folio-mapper memory cap is pending. Tell the coordinator before any production restart.

## Resume

1. **Finish the ETag branch.** Re-run the backend suite on the head commit, review it, open the PR, merge, and deploy to folio-enrich PROD.
2. **Decide the mapper fix.** Use the reproduction result to choose it, then ship it in the folio-mapper repo.
3. **Report to the coordinator** with before and after RSS figures.
