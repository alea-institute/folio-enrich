// Driven by backend/tests/test_stage_names_browser.py.
const assert = require('node:assert/strict');
const { openApp, makeJob, makeTag, run } = require('./page_harness.cjs');

const TEXT = 'Tenant pays rent.';
const JOB_ID = '11111111-1111-4111-8111-111111111111';

async function openJob(browser) {
  const job = makeJob(JOB_ID, TEXT, { annotations: [makeTag(TEXT, 'Tenant', 'party', ['Lessee'])] });
  const app = await openApp(browser, ({ path }) => (path === `/enrich/${JOB_ID}` ? { json: job } : undefined), { query: `?job=${JOB_ID}` });
  await app.page.locator('.annotation-span').first().waitFor();
  await app.settled();
  return app;
}

async function everyStageHasAName(browser) {
  const { page, errors } = await openJob(browser);
  // Roles and names are matched as assistive technology sees them, so hidden stages are not found.
  const stages = page.getByRole('group', { name: 'Pipeline stages' }).getByRole('button');
  assert.equal(await stages.count(), 8);
  assert.equal(await page.locator('[role="progressbar"] [tabindex], [aria-hidden="true"] [tabindex="0"]').count(), 0, 'a stage is still hidden');
  await stages.first().focus();
  await page.keyboard.press('Enter');
  assert.equal(await stages.first().getAttribute('aria-expanded'), 'true');
  assert.ok(await page.locator('#pplDetail').isVisible());
  assert.deepEqual(errors, []);
}

async function progressIsStillReported(browser) {
  const { page, errors } = await openJob(browser);
  assert.equal(await page.getByRole('progressbar', { name: 'Pipeline progress' }).getAttribute('aria-valuenow'), '8');
  assert.deepEqual(errors, []);
}

run({ everyStageHasAName, progressIsStillReported });
