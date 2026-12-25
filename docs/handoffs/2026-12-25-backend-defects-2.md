---
topic: backend-defects-2
written_at: "2026-12-25"
branch: "claude/handoff-backend-defects-2"
---

# Handoff: large jobs, import formats, and exports

**Public path:** `docs/handoffs/2026-12-25-backend-defects-2.md`. There is no private companion.

## State

Round one (`2026-12-25-backend-defects.md`) is merged. Fourteen new pull requests are open against `main`. All of them merge together without a conflict in the order below.

| Order | Area | Pull requests |
|---|---|---|
| 1 | Large jobs | #215 reads and writes in pieces, then #216 saves and edits off the event loop, then #217 hourly cleanup |
| 2 | PDF | #228 names pages that gave no text |
| 3 | Email | #224 accents, then #225 attached messages |
| 4 | Deleted and hidden text | #218 RTF, #219 Word |
| 5 | Markdown | #226 raw HTML, then #227 footnotes |
| 6 | Individuals | #220 copyright owners that wrap |
| 7 | Exports | #221 HTML highlights, #223 Neo4j links, #222 gold records |

"Then" marks a branch that contains the one before it.

These settle items 1 to 3 under "Remaining" in the first handoff.

## Evaluation

On the merged tree, every score equals `main`'s: named entities F1 0.976 (also when wrapped at 72 columns), propositions F1 0.742 on the development set and 0.339 on the held-out set.

## Constraints

- **The pipeline still changes a job while a save runs.** A save therefore copies the job's lists before it leaves the event loop. Keep that copy.
- **Edits go through `JobStore.update`.** It loads, changes, and saves in one step. A route that loads and saves by itself can lose another request's edit.
- **No paid model ran.** Tests use the repository's fakes.
- **One test changed its expectation.** #221 stops an HTML test from expecting a link inside a link, which browsers reject.

## Remaining

1. **The frontend does not show `notices`.** `/enrich/extract` returns them for a partly scanned PDF, and the browser uploads PDFs that way. Until the page shows them, only API jobs carry the sentence.
2. **A scan with a stamped line of text counts as read.**
3. **A Word style that hides text is not followed**, only the setting on the text itself.
4. **Automatic list numbers in Word files are lost.** Word computes them; the file does not hold them as text.
5. **The owner still decides** the label threshold, job cancelling, and how "Amazon.com®" reads.

## Next step

Review and merge in the order above. Then show `notices` in the frontend, and retire both handoffs.
