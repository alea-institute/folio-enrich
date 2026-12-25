---
topic: backend-defects
written_at: "2026-12-25"
branch: "claude/handoff-backend-defects"
---

# Handoff: backend defects in extraction, propositions, formats, and tests

**Public path:** `docs/handoffs/2026-12-25-backend-defects.md`. There is no private companion.

## State

Twenty-four pull requests are open against `main`. None is merged or deployed. All of them merge together without a conflict in the order below, and the merged tree keeps every evaluation score.

| Order | Area | Pull requests |
|---|---|---|
| 1 | Tests that failed at random | #162 Excel clock, #163 whole-app startup, #164 timing under load, #165 the user's own job folder |
| 2 | Large jobs | #166 reads leave the event loop |
| 3 | Matching | #167 names that wrap onto the next line |
| 4 | Individuals | #168 blank lines, #169 court and copyright names, #170 whole numbers, #171 defined terms |
| 5 | Propositions | #172 speaker, then #173 shared clause, then #174 assumed for argument; #175 trailing "and" |
| 6 | Text clean-up | #176 invisible characters, then #187 Windows punctuation |
| 7 | Formats | #177 RTF emoji, then #178 RTF tables, then #179 RTF notes; #180 no readable text, #181 error wording, #182 hidden HTML, #183 Markdown tables, #188 email without a boundary |

"Then" marks a branch that contains the one before it.

These settle items 4 (blank lines only) and 5 of `2026-12-25-exports-live-propositions.md`, and both test flaws it lists. They also name its unexplained failure: `test_empty_note_deletes_the_saved_one`.

## Evaluation

| Set | Before | After |
|---|---|---|
| Named entities, F1 | 0.976 | 0.976 |
| Named entities wrapped at 72 columns, F1 | 0.967 | 0.976 |
| Propositions, development F1 | 0.742 | 0.742 |
| Propositions, held-out F1 | 0.339 | 0.339 |

## Constraints

- **Merge #163 and #164 first.** Until then, any branch can fail one of five timing tests on a busy machine.
- **Regex individuals have no scored set.** #168 to #171 rest on tests and on a read of every changed mention in the demos and Palsgraf.
- **No paid model ran.** Tests use the repository's fakes.
- **One test changed its expectation.** #168 applies the trademark test's original pattern to one paragraph at a time, because that test pinned the blank-line defect.

## Remaining

1. **Saving and editing a large job still block the server**, for about 1.4 s and 3 s at 62 MB. The pipeline changes a job while it saves, so a save needs a snapshot before it can leave the event loop.
2. **A PDF with some scanned pages** gives no notice. A blank page looks the same as a scan.
3. **Markdown** keeps raw HTML tags and footnote marks in the text.
4. **The owner still decides** the label threshold, job cancelling, and how "Amazon.com®" reads.

## Next step

Review and merge in the order above, then retire this handoff.
