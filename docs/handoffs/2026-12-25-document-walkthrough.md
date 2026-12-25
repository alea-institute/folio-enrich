---
topic: document-walkthrough
written_at: "2026-12-25"
branch: "claude/fe-walkthrough-handoff"
---

# Handoff: document walkthrough

**Public path:** `docs/handoffs/2026-12-25-document-walkthrough.md`. There is no private companion.

## State

Six documents went through the merged app with a stub model: a 108-page services agreement (PDF), a court order (PDF), a patent (Markdown), a lease (DOCX with a table and footnotes), an email with an attachment, and a scanned PDF. Each went through upload, progress, reading, correction, removal, notes, all 13 exports, a reload, and a later reopening. Each defect below has one open pull request against `main`, from a `claude/fe-…` branch, with browser tests that fail on `main`.

| Area | Branches |
|---|---|
| Lost or wrong work | `keep-model`, `two-tabs`, `nested-tags`, `provider-check` |
| Long documents | `stream-lists`, `quiet-finish`, `loading-job` |
| Keyboard | `swap-keys`, `run-focus` |
| Messages | `next-steps` |

## Merge order

Any order works. A trial merge of all ten onto `main`, together with pull requests #209 to #214, had no conflicts.

## Constraints

- **No paid model ran.** A local stub answered every model request by fixed rules.
- **No physical phone, Safari, or screen reader.** Phone checks used Chromium emulation.

## For the API and pipeline

1. **Removing a tag replaces its note.** `reject` saves "Removed as false positive" over the reader's words. Passing `comment=None` when a note exists would keep it. Bulk removal does the same.
2. **No export carries ratings or notes.** All 13 formats leave out removed tags correctly.
3. **Long jobs are slow on the server.** Each removal on the 108-page job takes about 2 seconds, and so does each download of it. The job is about 29 MB as JSON; its metadata takes 11 MB of that. One concept lookup took 8 seconds while a 108-page run was in progress, and 0.01 seconds when repeated. The cause of that wait is not confirmed.
4. **The status says "Finalize" two seconds into a run.** The early property stage sets `extracting_properties` while most work is still ahead.
5. **An email's attachment is dropped without a word.** The reader is not told that its text is missing.

## Next step

Review and merge the pull requests, then retire this handoff.
