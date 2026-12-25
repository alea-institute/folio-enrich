// Driven by backend/tests/test_remove_focus_browser.py.
const assert = require('node:assert/strict');
const { openApp, makeJob, makeTag, run } = require('./page_harness.cjs');

const TEXT = 'Tenant pays rent. Landlord repairs the roof.';
const JOB_ID = '11111111-1111-4111-8111-111111111111';

async function openJob(browser, { reject = () => ({ json: { status: 'rejected', same_concept_count: 0 } }) } = {}) {
  const job = makeJob(JOB_ID, TEXT, { annotations: [
    makeTag(TEXT, 'Tenant', 'one', ['Lessee']), makeTag(TEXT, 'rent', 'two', ['Rent']), makeTag(TEXT, 'Landlord', 'three', ['Lessor']),
  ] });
  const app = await openApp(browser, ({ path }) => {
    if (path === `/enrich/${JOB_ID}`) return { json: job };
    if (path.endsWith('/reject')) return reject();
    if (path.endsWith('/restore')) return { json: { status: 'restored' } };
    return undefined;
  }, { query: `?job=${JOB_ID}` });
  const { page, settled } = app;
  await page.locator('.annotation-span').first().waitFor();
  await settled();
  return {
    ...app,
    focused: () => page.evaluate(() => document.activeElement.dataset.annId || document.activeElement.id || document.activeElement.tagName),
    removeByKeyboard: async id => {
      await page.locator(`.annotation-span[data-ann-id="${id}"]`).focus();
      await page.keyboard.press('Enter');
      await page.locator('#tooltip [data-remove-tag]').focus();
      await page.keyboard.press('Enter');
      await page.keyboard.press('Enter');
      await settled();
    },
  };
}

async function removeAndUndoKeepThePlace(browser) {
  const { page, errors, focused, removeByKeyboard, settled } = await openJob(browser);
  await removeByKeyboard('two');
  assert.equal(await focused(), 'two', 'focus left the text after Remove');
  assert.equal(await page.locator('#undoToast').getAttribute('role'), 'status');
  await page.locator('#undoToast [data-undo-tag]').focus();
  await page.keyboard.press('Enter');
  await settled();
  await page.waitForTimeout(300);
  assert.equal(await focused(), 'two', 'focus left the text after Undo');
  assert.deepEqual(errors, []);
}

async function hiddenTagPassesFocusOn(browser) {
  const { page, errors, focused, removeByKeyboard } = await openJob(browser);
  await page.evaluate(() => setAnnFilter('hide-dismissed', null));
  await removeByKeyboard('two');
  assert.equal(await focused(), 'three', 'focus did not move to the next tag');
  assert.deepEqual(errors, []);
}

async function refusedRemovalKeepsThePlace(browser) {
  const { page, errors, focused, removeByKeyboard } = await openJob(browser, { reject: () => ({ status: 500, json: {} }) });
  await removeByKeyboard('one');
  await page.locator('#infoToast').getByText('The tag was not removed').waitFor();
  assert.equal(await focused(), 'one');
  assert.deepEqual(errors, []);
}

async function detailPanelKeepsFocus(browser) {
  const { page, errors, settled } = await openJob(browser);
  await page.locator('.annotation-span[data-ann-id="one"]').click();
  await page.keyboard.press('Escape');
  await page.evaluate(() => { document.getElementById('detailContent').style.display = 'block'; renderDetailDismissBtn('one'); });
  await page.locator('#detailDismissBtn').focus();
  await page.keyboard.press('Enter');
  await page.keyboard.press('Enter');
  await settled();
  assert.equal(await page.evaluate(() => document.activeElement.id), 'detailDismissBtn');
  assert.match(await page.locator('#detailDismissBtn').innerText(), /Restore tag/);
  assert.deepEqual(errors, []);
}

async function undoWaitsForItsReader(browser) {
  const { page, errors, removeByKeyboard } = await openJob(browser);
  await page.clock.install();
  await removeByKeyboard('one');
  await page.locator('#undoToast [data-undo-tag]').focus();
  await page.clock.runFor(9000);
  assert.equal(await page.locator('#undoToast').count(), 1, 'Undo went while it had focus');
  await page.locator('.annotation-span[data-ann-id="two"]').focus();
  await page.clock.runFor(3000);
  assert.equal(await page.locator('#undoToast').count(), 0);
  assert.deepEqual(errors, []);
}

run({ removeAndUndoKeepThePlace, hiddenTagPassesFocusOn, refusedRemovalKeepsThePlace, detailPanelKeepsFocus, undoWaitsForItsReader });
