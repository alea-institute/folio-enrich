// A reader corrects a tag's concept without a mouse. Driven by backend/tests/test_swap_keys_browser.py.
const assert = require('node:assert/strict');
const { openApp, makeJob, makeTag, run } = require('./page_harness.cjs');

const TEXT = 'The claim survives. The second claims fail.';
const JOB = '11111111-1111-4111-8111-111111111111';

async function openAlternatives(browser, { failAfterSwap = false } = {}) {
  const job = makeJob(JOB, TEXT, { annotations: [
    makeTag(TEXT, 'claim', 'first', ['Claim', 'Cause of Action']),
    makeTag(TEXT, 'claims', 'second', ['Claim', 'Cause of Action']),
  ] });
  const promoted = [];
  const app = await openApp(browser, ({ method, path, body, route }) => {
    if (method === 'GET' && path === `/enrich/${JOB}`) return { json: job };
    if (path.endsWith('/promote')) { promoted.push(body.concept_index); return { json: { promoted_iri: 'https://example.org/CauseofAction' } }; }
    if (path.endsWith('/cascade-promote')) return { json: { updated_count: 1 } };
    if (!path.startsWith('/concepts/') || method !== 'GET') return undefined;
    if (failAfterSwap && promoted.length) return { status: 500, json: {} };
    const label = route.request().url().includes('Cause') ? 'Cause of Action' : 'Claim';
    const iri = `https://example.org/${label.replace(/\W/g, '')}`;
    return { json: { iri, label, branch: 'Event', hierarchy_path: [{ iri_hash: 'Event', iri: 'https://example.org/Event', label: 'Event' }, { iri_hash: iri, iri, label }] } };
  }, { query: `?job=${JOB}` });
  const { page } = app;
  await page.locator('[data-ann-id="first"]').focus();
  await page.keyboard.press('Enter');
  const toggle = page.locator('.hierarchy-alts-toggle');
  await toggle.waitFor();
  await page.keyboard.press('Escape');
  await toggle.focus();
  await page.keyboard.press('Enter');
  const row = page.getByRole('button', { name: 'Use Cause of Action instead' });
  return { ...app, promoted, row, focus: () => page.evaluate(() => document.activeElement.textContent.trim()) };
}

async function keyboardSwapsTheConcept(browser) {
  const { page, promoted, row, focus, errors } = await openAlternatives(browser);
  await row.waitFor();
  assert.match(await focus(), /^Alternatives/, 'opening the alternatives lost the focus');
  for (let i = 0; i < 8 && !await row.evaluate(node => node === document.activeElement); i += 1) await page.keyboard.press('Tab');
  await page.keyboard.press('Enter');
  const dialog = page.locator('#cascadeModal');
  await dialog.locator('xpath=self::*[contains(@class,"visible")]').waitFor();
  assert.deepEqual(promoted, [1]);
  assert.equal(await page.locator('.annotation-span[data-ann-id="first"]').getAttribute('data-label'), 'Cause of Action');
  await page.keyboard.press('Escape');
  await dialog.waitFor({ state: 'hidden' });
  await page.waitForTimeout(100);
  assert.match(await focus(), /^Alternatives/, 'closing the dialog lost the focus');
  assert.deepEqual(errors, []);
}

async function mouseStillSwaps(browser) {
  const { page, promoted } = await openAlternatives(browser);
  await page.locator('.alt-node').click();
  await page.locator('#cascadeModal.visible').waitFor();
  assert.deepEqual(promoted, [1]);
}

async function failedDetailsReturnToTheTag(browser) {
  const { page, row } = await openAlternatives(browser, { failAfterSwap: true });
  await row.focus();
  await page.keyboard.press('Enter');
  const dialog = page.locator('#cascadeModal');
  await page.locator('#cascadeModal.visible').waitFor();
  await page.keyboard.press('Escape');
  await dialog.waitFor({ state: 'hidden' });
  await page.waitForFunction(() => document.activeElement.dataset.annId === 'first', null, { timeout: 3000 });
}

run({ failedDetailsReturnToTheTag, keyboardSwapsTheConcept, mouseStillSwaps });
