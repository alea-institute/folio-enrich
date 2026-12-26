---
topic: backend-defects-3
written_at: "2026-12-25"
branch: "claude/handoff-backend-defects-3"
---

# Handoff: numbers, notices, and long documents

**Public path:** `docs/handoffs/2026-12-25-backend-defects-3.md`. There is no private companion.

## State

Fifteen new pull requests are open against `main`. Round two (`2026-12-25-backend-defects-2.md`) is still open too, with #239 in place of #225 and #240 in place of #227. Both rounds merge together without a conflict in the order below.

| Order | Area | Pull requests |
|---|---|---|
| 1 | PDF, after #228 | #251 stamped scans, then #265 sentences over a page break |
| 2 | Page, after #228 | #252 shows the notices |
| 3 | Individuals | #253 contract sections, then #255 citations that wrap; #254 addresses |
| 4 | Word, after #219 | #256 hiding styles, then #257 automatic numbers |
| 5 | RTF, after #218 | #258 list numbers |
| 6 | HTML | #259 list numbers, then #260 footnote marks |
| 7 | Markdown, after #240 | #261 list numbers |
| 8 | Email, after #239 | #263 wrong encodings, then #264 quoted lines |
| 9 | HTML export, after #221 | #262 two tags on the same words |

"Then" and "after" mark a branch that contains the one before it.

These settle items 1 to 4 under "Remaining" in the second handoff.

## Evaluation

On the merged tree, every score equals `main`'s: named entities F1 0.976 (also when wrapped at 72 columns), propositions F1 0.742 on the development set and 0.339 on the held-out set. Neither evaluation counts citations or addresses. Their pull requests compare every mention in the demo texts instead.

## Constraints

- **#252 and #236 add tests at the same place.** Keep both sides. The page itself merges cleanly.
- **Numbers are now part of the text.** A document read again gets longer text, so its offsets differ from those in an old job. Saved jobs do not change.
- **Three existing tests changed one expectation each.** #221 (round two), #253, and #261 name them and say why.
- **No paid model ran.** Tests use the repository's fakes.

## Remaining

1. **A PDF footnote still stands inside a sentence that runs over the page**, and its mark still reads as a number in the text.
2. **An HTML file from a word processor can lack the outline number.** LibreOffice writes "1.1" as a nested list, and a browser shows "1." there. The text follows the browser.
3. **A page reload loses the notice about unread pages**, because the job does not store it.
4. **Name recognition takes a heading into a name**, such as "ARTICLE VI Conditions". The model does this, not a pattern.
5. **Word numbers were compared with LibreOffice, not with Word.** Two of 1,200 differ, both under the rare "never restart" setting.
6. **The owner still decides** the label threshold, job cancelling, and how "Amazon.com®" reads.

## Next step

Review and merge in the order above, after round two. Then retire the three handoffs.
