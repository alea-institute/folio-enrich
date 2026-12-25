---
topic: removals-stages-downloads
written_at: "2026-12-25"
branch: "claude/removals-exports-handoff"
---

# Handoff: removals, run stages, and downloads

**Public path:** `docs/handoffs/2026-12-25-removals-stages-downloads.md`. There is no private companion.

## State

Eight pull requests are open against `main`, one for each cause:

1. `claude/settings-blank`: the server refuses a blank provider or model.
2. `claude/skip-link`: the first Tab stop leads to the first tag.
3. `claude/real-stage`: a run shows the stage at work.
4. `claude/removal-keeps-note`: a removal keeps the reader's note, and Undo gives back the rating.
5. `claude/one-tag-edits`: an edit of one tag reads that tag, not the whole job. Contains 4.
6. `claude/faster-downloads`: several downloads share one read. Contains 5.
7. `claude/export-ratings`: twelve formats carry ratings and notes. Contains 6.
8. `claude/email-attachment-notice`: an email's unread files are named. Contains #252.

## Constraints

- Merge 4, 5, 6, and 7 in that order. Merge #252 before 8. The rest stand alone.
- `JobStore.update_tags` depends on the layout that `dump_job` writes. A change to that layout sends every edit down the slow path, and `test_one_tag_edits.py` then fails.
- `load_snapshot` returns a shared job. Do not change it.
- A stage that joins the parallel phase must set its status through `show_status`.

## Known limits

- RDF downloads of a 45 MB job still take about three seconds, most of them inside rdflib.
- Opening a job of that size still takes about one second.
- Notes that an earlier removal overwrote cannot be recovered.
- Outlook attachment names were tested with a stand-in, not with a real `.msg` file.
- When a mail program splits a message's text around an attachment, only the first part is read. This is older than these changes.

## Next step

Review and merge in the order above. Then check the split-text email case, which can lose words.
