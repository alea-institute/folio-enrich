// Driven by backend/tests/test_concepts_fallback_browser.py.
const assert = require('node:assert/strict');
const { openApp, makeJob, makeTag, run } = require('./page_harness.cjs');

const TEXT = 'Tenant pays rent. Landlord repairs the roof.';
const JOB_ID = '11111111-1111-4111-8111-111111111111';

async function listsConceptsWhen(browser, answer) {
  const job = makeJob(JOB_ID, TEXT, { annotations: [makeTag(TEXT, 'Tenant', 'one', ['Lessee']), makeTag(TEXT, 'rent', 'two', ['Rent'])] });
  const { page, errors, settled } = await openApp(browser, ({ path }) => {
    if (path === `/enrich/${JOB_ID}`) return { json: job };
    if (path === '/concepts/batch') return answer;
    return undefined;
  }, { query: `?job=${JOB_ID}` });
  await page.locator('.annotation-span').first().waitFor();
  await page.locator('.tab[data-tab="concepts"]').click();
  await settled();
  const text = await page.locator('#conceptsList').innerText();
  assert.match(text, /Lessee/, `the tab hid the concepts: ${text}`);
  assert.match(text, /Rent/);
  assert.deepEqual(errors, []);
}

const serverErrorListsConcepts = browser => listsConceptsWhen(browser, { status: 500, json: {} });
const lostConnectionListsConcepts = browser => listsConceptsWhen(browser, 'abort');

run({ serverErrorListsConcepts, lostConnectionListsConcepts });
