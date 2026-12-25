---
written_at: "2026-12-25"
branch: "claude/drain-1224-fe-6-annotation-polish"
---
# Handoff: annotation UI polish on current main

## State
- **Landed on the branch:** pull request 78's keyboard focus, review labels, empty states, and error recovery,
  replayed on `main` at `47b8e89` with their browser scenarios.
- **Adapted to newer `main`:** a validation link's session applies only to its own job, documents enriched
  with both ontologies never offer annotation, and an imported review set points to its review queue.
- **Plan:** `docs/plans/2026-10-26-1227-feat-annotation-ui-polish-plan.md` (see its landing note).

## Constraints
- Gold data, tagging policy, the human validation step, and default-off flags are unchanged.
- Browser scenarios skip without Chromium. Count them as run before trusting a green suite.
- `FAST_ANNOTATION_SCREENSHOTS=<directory>` makes the annotation scenarios write screenshots. Do not commit them.

## Next step
Review and merge the pull request, then close out item fe-6. Resume from this file; there is no private
companion.
