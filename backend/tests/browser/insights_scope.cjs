// Driven by backend/tests/test_insights_scope_browser.py.
const assert = require('node:assert/strict');
const { openApp, run } = require('./page_harness.cjs');

const EMPTY = { total_feedback: 0 };

async function noDocumentShowsNoOtherFeedback(browser) {
  const asked = [];
  const { page } = await openApp(browser, ({ path }) => {
    if (!path.startsWith('/feedback/insights')) return undefined;
    asked.push(path);
    return { json: EMPTY };
  });
  await page.locator('.tab[data-tab="insights"]').click();
  await page.locator('#insightsPanel').getByText('Open a document to see its feedback.').waitFor();
  assert.deepEqual(asked, [], '"This Job" asked for every job');
  const all = page.getByRole('button', { name: 'All Jobs' });
  await all.click();
  await page.locator('#insightsPanel').getByText('No feedback yet').waitFor();
  assert.deepEqual(asked, ['/feedback/insights']);
  assert.equal(await all.getAttribute('aria-pressed'), 'true');
}

async function clearingSaysHowMuchItRemoves(browser) {
  const { page } = await openApp(browser, () => undefined);
  const questions = [];
  page.on('dialog', dialog => { questions.push(dialog.message()); void dialog.dismiss(); });
  await page.evaluate(() => clearAllFeedback());
  assert.deepEqual(questions, ['Clear ratings and notes on every document? This cannot be undone.']);
}

run({ noDocumentShowsNoOtherFeedback, clearingSaysHowMuchItRemoves });
