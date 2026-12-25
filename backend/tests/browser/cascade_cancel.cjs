// Driven by backend/tests/test_cascade_cancel_browser.py.
const assert = require('node:assert/strict');
const { openApp, makeJob, makeTag, run } = require('./page_harness.cjs');

const TEXT = 'The claim survives. The second claims fail. Every claimant agrees.';
const JOB = '11111111-1111-4111-8111-111111111111';

// Three tags share a concept. Changing one offers to change the other two.
async function openCascade(browser) {
  const job = makeJob(JOB, TEXT, { annotations: [
    makeTag(TEXT, 'claim', 'first', ['Claim', 'Cause of Action']),
    makeTag(TEXT, 'claims', 'second', ['Claim', 'Cause of Action']),
    makeTag(TEXT, 'claimant', 'third', ['Claim', 'Cause of Action']),
  ] });
  const cascades = [];
  const app = await openApp(browser, ({ method, path, body }) => {
    if (method === 'GET' && path === `/enrich/${JOB}`) return { json: job };
    if (path.endsWith('/promote')) return { json: { promoted_iri: 'https://example.org/CauseofAction' } };
    if (path.endsWith('/cascade-promote')) { cascades.push(body.annotation_ids); return { json: { updated_count: 2 } }; }
  }, { query: `?job=${JOB}` });
  const { page } = app;
  await page.locator('[data-ann-id="first"]').waitFor();
  await page.waitForFunction(() => !location.search.includes('job='));
  await page.evaluate(() => promoteConcept('first', 1));
  await page.locator('#cascadeModal.visible').waitFor();
  return { ...app, cascades, dialog: page.locator('#cascadeModal') };
}

async function enterOnCancelChangesNothing(browser) {
  const { page, errors, settled, cascades, dialog } = await openCascade(browser);
  await dialog.getByRole('button', { name: 'Cancel' }).focus();
  await page.keyboard.press('Enter');
  await dialog.waitFor({ state: 'hidden' });
  await settled();
  assert.deepEqual(cascades, [], 'Cancel applied the change');
  assert.equal(await page.locator('[data-ann-id="second"]').getAttribute('data-label'), 'Claim');
  assert.deepEqual(errors, []);
}

async function clickOutsideLeavesNothingArmed(browser) {
  const { page, errors, settled, cascades, dialog } = await openCascade(browser);
  await page.mouse.click(5, 5);
  await dialog.waitFor({ state: 'hidden' });
  await page.locator('[data-ann-id="second"]').focus();
  await page.keyboard.press('Enter');
  await page.locator('#tooltip.visible').waitFor();
  await settled();
  assert.deepEqual(cascades, [], 'Enter applied a change from a closed dialog');
  assert.deepEqual(errors, []);
}

async function enterStillApplies(browser) {
  const { page, errors, settled, cascades, dialog } = await openCascade(browser);
  await dialog.locator('.cascade-check').first().focus();
  await page.keyboard.press('Enter');
  await dialog.waitFor({ state: 'hidden' });
  await settled();
  assert.deepEqual(cascades, [['second', 'third']], 'Enter on a checkbox applies once');
  assert.deepEqual(errors, []);
}

async function applyButtonAppliesOnce(browser) {
  const { page, errors, settled, cascades, dialog } = await openCascade(browser);
  await dialog.getByRole('button', { name: 'Apply (2)' }).focus();
  await page.keyboard.press('Enter');
  await dialog.waitFor({ state: 'hidden' });
  await settled();
  assert.deepEqual(cascades, [['second', 'third']]);
  assert.deepEqual(errors, []);
}

run({ enterOnCancelChangesNothing, clickOutsideLeavesNothingArmed, enterStillApplies, applyButtonAppliesOnce });
