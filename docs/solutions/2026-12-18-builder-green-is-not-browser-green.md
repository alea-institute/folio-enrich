---
title: "A builder's green suite is not a browser-green or CI-green suite: rerun on the host before every push"
date: 2026-12-18
repo: folio-enrich
tags: [testing, browser, playwright, ci, sandbox, review-sets, environment]
component: backend/tests/browser
---

# Problem

Sandboxed builders report the backend suite green, and the push still breaks. Three gaps caused
every false green during the review-sets work (pull requests 100 and 101):

- **No browser in the sandbox.** `backend/tests/test_review_set_browser.py` drives
  `backend/tests/browser/review_set_ui.cjs` through Chromium. `backend/tests/browser_support.py`
  skips those scenarios when no launchable Chromium exists, so a builder's run reports them as
  skipped, not failed.
- **Tests that read git history.** A test rebuilt a legacy job by running `git archive <sha>` at
  test time. It passed locally and failed the required `backend-tests` check, which runs on a
  shallow checkout without that commit.
- **A fresh environment on the wrong Python.** `uv sync` picked Python 3.14 for a new
  environment. spaCy's pydantic-v1 path then failed at import, and the app would not start.

# What the gaps hid

- An export button that fetched the file (the server answered 200) and never saved it. The page's
  own busy guard swallowed the click on the temporary download anchor. No error appeared anywhere.
- Stale errors left beside a saved decision, and an overlap picker that stopped rendering.
- Roughly one in three page-touching rounds came back with scenarios failing only in Chromium.

Some of those failures were stale test lookups, and some were real page defects. Reading the
assertion did not tell them apart. Loading the page against a real server did.

# Guidance

1. **Rerun the whole suite on the host before pushing any change that touches `frontend/index.html`
   or a review route.** Count the browser scenarios as run, not skipped.
2. **When a browser scenario fails, check the page against a real server before blaming the test.**
   Start the backend on a throwaway `FOLIO_ENRICH_JOBS_DIR`, open the page in Chromium, and watch
   the request log.
3. **A download assertion must read the file.** Check its name, its contents, and its revision. A
   scenario that only waits for a download event passed while the export was empty of meaning.
4. **Tests must not shell out to git or depend on history.** Generate the record once, commit it as
   a fixture with the producing commit named beside it (see
   `backend/tests/fixtures/legacy_review_job.json` and the fixtures README), and prove the test
   passes in a copy of the tree with no `.git` directory.
5. **Build a fresh environment with `uv sync --frozen --extra dev --python 3.13`**, then install
   the spaCy model the suite needs. Without the model, about ninety unrelated tests fail.
6. **Ask builders to run every scenario's setup path under plain Node with fakes.** It catches
   exceptions before the first browser assertion and shortens the round trip. It does not replace
   the host run.

# When this applies

Any change dispatched to a sandboxed worker that touches the page, the browser scenarios, or the
test environment. A backend-only change with no page effect still needs the required CI check, and
the shallow-checkout rule applies to it too.
