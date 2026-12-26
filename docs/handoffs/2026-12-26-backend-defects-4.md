---
topic: backend-defects-4
written_at: "2026-12-26"
branch: "claude/handoff-backend-defects-4"
---

# Handoff: footnotes, headings, transcripts, and series of sections

**Public path:** `docs/handoffs/2026-12-26-backend-defects-4.md`. There is no private companion.

## State

Nine new pull requests are open against `main`. They build on round three and on its replacements, #267 to #274. All of them merge together in the order below.

| Order | Area | Pull requests |
|---|---|---|
| 1 | PDF, after #274 | #289 footnotes, then #291 margin line numbers and #295 citations cut by a page break |
| 2 | Page and jobs, in place of #252 | #288 keeps the notice about unread pages |
| 3 | HTML, after #273 | #287 outline numbers |
| 4 | Names, after #264 | #290 headings |
| 5 | Citations, after #269 | #292 series of sections |
| 6 | Addresses, after #268 | #293 states and ZIP codes |
| 7 | Triples | #294 blank signature lines |

"Then" and "after" mark a branch that contains the one before it.

#267 replaces #251, #268 replaces #254, #269 replaces #253 and #255, #270 replaces #256, #271 replaces #257, #272 replaces #258, #273 replaces #259 and #260, and #274 replaces #265. #252 and #261 to #264 have no replacement.

These settle items 1 to 4 under "Remaining" in the third handoff.

## Evaluation

On the merged tree, every score equals `main`'s: named entities F1 0.976 (also when wrapped at 72 columns), propositions F1 0.742 on the development set and 0.339 on the held-out set. Neither evaluation counts citations or addresses. In the demo texts, every true citation and address stays, and eight addresses gain their state and ZIP code.

## Six more documents

A complaint, a deposition, a statute, a contract with exhibits, a two-column brief, and a schedule of tables ran through the whole pipeline: the deposition as PDF and text, and the others as Word, PDF, RTF, and HTML. The deposition broke, and #291 fixes it. The others read whole, apart from the limits below. They led to #292, #293, and #294.

## Constraints

- **Merge #288 instead of #252.** #252 conflicts with `main` in two browser test files. #288 contains it, with that conflict resolved.
- **#284 and #288 add tests at the same place.** The later one conflicts in two browser test files. #288's side holds both.
- **Text changes.** A PDF read again can have other offsets than in an old job. Saved jobs do not change.
- **No paid model ran.** Tests use the repository's fakes.

## Remaining

1. **LibreOffice's plain HTML export has no "1.1".** It says only "1.", as a browser shows. Its XHTML export has the number, and #287 reads it.
2. **A list nested thousands of levels deep reads slowly.** `main` does the same.
3. **A word that a line's end splits at its own hyphen can lose it.** A PDF's "ten- / minute" reads "tenminute", and a text file's reads "ten- minute".
4. **"MR" before a lawyer's surname can read as a name.**
5. **The owner still decides** the label threshold, job cancelling, and how "Amazon.com®" reads.

## Next step

Review and merge in the order above, after round three. Then retire the four handoffs.
