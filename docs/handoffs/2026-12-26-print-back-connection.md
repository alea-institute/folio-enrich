---
topic: print-back-connection
written_at: "2026-12-26"
branch: "claude/walkthrough-handoff-4"
---

# Handoff: printing, Back, and lost connections

**Public path:** `docs/handoffs/2026-12-26-print-back-connection.md`. There is no private companion.

## State

Seven pull requests are open against `main`, one for each cause:

1. `claude/steady-loop-test`: the event-loop test no longer counts a paused machine as a blocked loop. Test code only.
2. `claude/steady-columns`: buttons stay still while the detail panel opens. This also ends the hang in `classExportTiming`.
3. `claude/print-document`: the open tab prints in full, without the controls.
4. `claude/triple-badges-once`: a triple shows each linked concept once.
5. `claude/back-to-document`: Back returns to the last document.
6. `claude/plain-connection-errors`: a lost connection gets a plain message, and Insights can be tried again.
7. `claude/full-log-after-drop`: the run log is whole after the connection drops.

## Constraints

- The seven stand alone. Merge them in any order.
- All seven merge cleanly with each other and with #278 to #286.
- #284 and #288 list the same browser tests in a different order. So do #284 and #298. Whichever merges second needs both sides kept in `input_feedback.cjs` and `test_input_feedback_browser.py`.
- `history.state` now holds `{ job }` or `{ cleared: true }`. Code that calls `history.replaceState(null, …)` would lose the way back.
- `failureReason` words a failed request. Use it for new requests too.

## Known limits

- The address does not name the job, so a closed tab loses it. The owner decides whether it should.
- When the reply to a new run is lost after the server accepted it, a retry starts a second run.
- After a dropped connection, tags stop arriving until the run ends. The page still shows the stage.
- A badge in a triple names its concept only on hover.
- The log names formats in code, such as "DocumentFormat.PLAIN_TEXT". The same words sit in the bundled demos and the baseline fixtures.
- Printing was checked in Chromium only.

## Next step

Review and merge the seven. Then decide whether the address should name the job.
