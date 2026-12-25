---
topic: frontend-review
written_at: "2026-12-25"
branch: "claude/fe-handoff"
---

# Handoff: frontend review

**Public path:** `docs/handoffs/2026-12-25-frontend-review.md`. There is no private companion.

## State

A review of every screen at desktop and phone widths, by mouse, keyboard, and touch, found the defects below. Each has one open pull request against `main`, from a `claude/fe-…` branch. Nothing is merged or deployed. Each carries browser tests that fail on `main`.

| Area | Branches |
|---|---|
| Lost or wrong work | `cascade-cancel`, `overlap-rating`, `stale-document`, `reload-latest`, `upload-name`, `clear-notes`, `demo-choice` |
| Undo and removal | `bulk-undo`, `remove-focus`, `redraw-view` |
| Failed or slow answers | `settings-save`, `folio-update`, `ollama-setup`, `synthetic-cancel`, `copy-status`, `export-busy`, `entity-graph` |
| Insights and concepts | `insights-scope`, `insights-tab`, `concepts-fallback` |
| Phone layout and touch | `popover-anchor`, `triple-badges`, `graph-phone`, `graph-touch` |
| Keyboard, names, contrast | `dialog-focus`, `keyboard-reach`, `control-names`, `collapsed-panel`, `branch-colors`, `fixed-contrast` |

## Merge order

Any order works except these, which build on another branch:

1. `stale-document`, then `insights-scope`.
2. `branch-colors`, then `fixed-contrast` and `keyboard-reach`.

A trial merge of all 30 branches onto `main` had no conflicts.

## Constraints

- **No paid model ran.** Runs used the app without an AI provider, its demos, and test stubs.
- **No physical phone, Safari, or screen reader.** Phone and touch checks used Chromium emulation.
- **Tests can time out on a busy machine.** `test_review_set_browser.py` allows 30 seconds per scenario. Two of its scenarios timed out while other browsers ran, and passed in about 2.5 seconds alone. The event-loop stall test in `test_sweep_u4_event_loop.py` failed once the same way.

## Measured, no fix needed

A 350,000-character document with 4,000 tags opens in about 1 second. No action on it took longer than 0.25 seconds.

## Known gaps

1. **Entity graph nodes need a mouse or touch.** Keyboard movement between nodes needs its own design.
2. **Two open tabs do not follow each other.** `reload-latest` brings them together on a reload only.
3. **Bulk undo sends one request per tag.** The server has no route that restores several.
4. **A canceled document generation may still finish on the server.** The page stops listening.

## Next step

Review and merge the pull requests in the order above, then retire this handoff.
