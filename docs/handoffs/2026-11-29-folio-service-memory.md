---
topic: folio-service-memory
session: "ddfa33ef-73ef-442f-8a6b-77ca38176934"
written_at: "2026-11-29T12:46:52.225Z"
head: "137a4b4794b0f7eac26f85ccbc34cbeae2dcc416"
worktree: "folio-enrich-owl-etag"
branch: "docs/folio-service-memory-outcome"
---

# Handoff: FOLIO service memory on the production host

**Plan:** `docs/plans/2026-11-29-1200-fix-folio-service-memory-plan.md`. Its measurements and findings are the source of truth.

## Done (2026-11-29)

- **folio-enrich (PR #79, merged as `137a4b4`, deployed).** The weak ETag is now stored verbatim, and identical downloads skip the reload. The first conditional HEAD after deploy returned `304 Not Modified`; the old code got a 200 every time.
- **folio-mapper (host config only).** A systemd drop-in sets `MemoryHigh=3G` and `MemoryMax=4608M`, set above the 4.1 GiB lifetime peak so a repeat isn't killed. The base unit already has `Restart=always`. The service was restarted to drop its 5.4 GB footprint (RSS plus swap).
- **Host before and after** (`free -m`): swap fell from 3,676 to 440 MB, and available memory rose from 2,085 to 5,674 MB. All four services answer 200, locally and on their public routes.

## Findings that shape follow-up work

- **The mapper excess is a high-water mark, not a steady leak.** Locally, it plateaus at 1.37 GB after 80 candidate calls. Its only heavy event since its 2026-08-01 start was one 50-item LLM pipeline run, on 2026-08-18. That run likely caused the spike, but it hasn't been reproduced, because that needs an LLM key.
- **The mapper app logger doesn't reach the journal.** Only `print` output and tracebacks appear there, so a missing log line doesn't prove an event didn't happen.
- **Both venvs run CUDA torch builds on a CPU-only ARM host.** The mappings are file-backed, so the resident cost is small; a CPU-only wheel would save mainly disk space.

## Remaining

1. **Confirm the daily cycle.** After the next periodic check (about 24 hours after deploy), confirm the folio-enrich journal shows a 304 or "content is unchanged" line and no "ontology auto-updated" line. This is tracked on the cockpit ledger.
2. **Retire this handoff** once that check passes.
