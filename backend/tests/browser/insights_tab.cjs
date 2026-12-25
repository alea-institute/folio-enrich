// Driven by backend/tests/test_insights_tab_browser.py.
const assert = require('node:assert/strict');
const { openApp, makeJob, makeTag, run } = require('./page_harness.cjs');

const TEXT = 'Tenant pays rent.';
const JOB_ID = '11111111-1111-4111-8111-111111111111';

async function openInsights(browser, query) {
  const asked = [];
  const app = await openApp(browser, ({ path }) => {
    if (path === `/enrich/${JOB_ID}`) return { json: makeJob(JOB_ID, TEXT, { annotations: [makeTag(TEXT, 'Tenant', 'tag', ['Lessee'])] }) };
    if (!path.startsWith('/feedback/insights')) return undefined;
    asked.push(path);
    return { json: { total_feedback: 0 } };
  }, { query });
  await app.page.locator('.annotation-span').first().waitFor({ state: 'attached' });
  return { ...app, asked, empty: app.page.locator('#insightsPanel').getByText('No feedback yet') };
}

async function linkOpensInsights(browser) {
  const { asked, empty, errors } = await openInsights(browser, `?job=${JOB_ID}&tab=insights`);
  await empty.waitFor();
  assert.deepEqual(asked, [`/feedback/insights/${JOB_ID}`]);
  assert.deepEqual(errors, []);
}

async function clickLoadsOnce(browser) {
  const { page, asked, empty, errors } = await openInsights(browser, `?job=${JOB_ID}`);
  await page.locator('.tab[data-tab="insights"]').click();
  await empty.waitFor();
  assert.deepEqual(asked, [`/feedback/insights/${JOB_ID}`]);
  assert.deepEqual(errors, []);
}

run({ linkOpensInsights, clickLoadsOnce });
