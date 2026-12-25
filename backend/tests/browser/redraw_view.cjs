// Driven by backend/tests/test_redraw_view_browser.py.
const assert = require('node:assert/strict');
const { openApp, makeJob, makeTag, run } = require('./page_harness.cjs');

const TEXT = 'Tenant pays rent. Landlord repairs the roof.';
const JOB_ID = '11111111-1111-4111-8111-111111111111';
const job = makeJob(JOB_ID, TEXT, {
  annotations: [makeTag(TEXT, 'Tenant', 'kept', ['Lessee']), makeTag(TEXT, 'Landlord', 'removed', ['Lessor'], { state: 'rejected' })],
  metadata: { sentence_pos: [{ text: 'Tenant pays rent.', start: 0, tokens: ['Tenant', 'pays', 'rent', '.'], pos_tags: ['NOUN', 'VERB', 'NOUN', 'PUNCT'] }] },
});

async function openJob(browser) {
  const app = await openApp(browser, ({ path }) => (path === `/enrich/${JOB_ID}` ? { json: job } : undefined), { query: `?job=${JOB_ID}` });
  await app.page.locator('.annotation-span').first().waitFor();
  await app.settled();
  return app;
}

const uncertain = page => page.locator('label.toggle').filter({ has: page.locator('#hideUncertainToggle') });

async function partsOfSpeechSurvive(browser) {
  const { page, errors } = await openJob(browser);
  await page.locator('.layer-chip[data-layer="pos"]').click();
  const before = await page.locator('.pos-word').count();
  assert.ok(before > 0, 'the sample shows no parts of speech');
  await uncertain(page).click();
  assert.equal(await page.locator('.pos-word').count(), before, 'the highlights went while their button stayed on');
  assert.deepEqual(errors, []);
}

async function filterSurvives(browser) {
  const { page, errors } = await openJob(browser);
  await page.evaluate(() => setAnnFilter('only-dismissed', null));
  assert.equal(await page.locator('.annotation-span.ann-hidden').count(), 1);
  await uncertain(page).click();
  await uncertain(page).click();
  assert.equal(await page.locator('.annotation-span.ann-hidden').count(), 1, 'the redraw dropped the filter');
  assert.deepEqual(errors, []);
}

run({ partsOfSpeechSurvive, filterSurvives });
