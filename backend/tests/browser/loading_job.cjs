// A document on its way from the server says so. Driven by backend/tests/test_loading_job_browser.py.
const assert = require('node:assert/strict');
const { openApp, makeJob, makeTag, run } = require('./page_harness.cjs');

const TEXT = 'Tenant pays rent.';
const JOB = '11111111-1111-4111-8111-111111111111';

async function openSlowly(browser, reply) {
  let answer;
  const gate = new Promise(resolve => { answer = resolve; });
  const app = await openApp(browser, async ({ path }) => {
    if (path !== `/enrich/${JOB}`) return undefined;
    await gate;
    return reply;
  }, { query: `?job=${JOB}` });
  const { page } = app;
  await page.waitForTimeout(300);
  const shown = () => page.evaluate(() => [document.getElementById('emptyState').innerText.trim(), document.getElementById('statusText').textContent]);
  return { ...app, answer, shown };
}

async function slowDocumentSaysItIsLoading(browser) {
  const { page, answer, shown, errors } = await openSlowly(browser, { json: makeJob(JOB, TEXT, { annotations: [makeTag(TEXT, 'rent', 'r', ['Rent'])] }) });
  assert.deepEqual(await shown(), ['Loading document…', 'Loading document…']);
  answer();
  await page.locator('.annotation-span').waitFor();
  assert.equal((await shown())[1], 'Completed: 1 annotations');
  assert.deepEqual(errors, []);
}

async function missingDocumentReturnsTheWorkspace(browser) {
  const { page, answer, shown } = await openSlowly(browser, { status: 404, json: { detail: 'Job not found' } });
  answer();
  await page.waitForFunction(() => document.getElementById('statusText').textContent !== 'Loading document…');
  const [empty, status] = await shown();
  assert.match(empty, /No annotations yet\s+Paste a legal document/);
  assert.equal(status, 'Ready');
}

run({ slowDocumentSaysItIsLoading, missingDocumentReturnsTheWorkspace });
