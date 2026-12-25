// Driven by backend/tests/test_clear_notes_browser.py.
const assert = require('node:assert/strict');
const { openApp, makeJob, makeTag, run } = require('./page_harness.cjs');

const TEXT = 'Tenant pays rent.';
const JOB_ID = '11111111-1111-4111-8111-111111111111';

async function clearingRemovesNotes(browser) {
  const tag = { ...makeTag(TEXT, 'Tenant', 'tag', ['Lessee']), feedback: [{ rating: 'up', comment: 'Wrong party' }] };
  const { page } = await openApp(browser, ({ path, method }) => {
    if (path === `/enrich/${JOB_ID}`) return { json: makeJob(JOB_ID, TEXT, { annotations: [tag] }) };
    if (path === '/feedback' && method === 'DELETE') return { json: { deleted: 1 } };
    return path.startsWith('/feedback/insights') ? { json: { total_feedback: 0 } } : undefined;
  }, { query: `?job=${JOB_ID}` });
  page.on('dialog', dialog => dialog.accept());
  const note = async () => {
    await page.locator('.annotation-span').first().click();
    return page.locator('#tooltipNoteInput').inputValue();
  };
  await page.locator('.annotation-span').first().waitFor();
  assert.equal(await note(), 'Wrong party');
  await page.keyboard.press('Escape');
  await page.evaluate(() => clearAllFeedback());
  assert.equal(await note(), '');
}

run({ clearingRemovesNotes });
