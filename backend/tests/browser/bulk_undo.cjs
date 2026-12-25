// Driven by backend/tests/test_bulk_undo_browser.py.
const assert = require('node:assert/strict');
const { openApp, makeJob, makeTag, run } = require('./page_harness.cjs');

const TEXT = 'Tenant pays rent. A lessee may leave. The renter keeps the key.';
const JOB_ID = '11111111-1111-4111-8111-111111111111';
const IDS = ['one', 'two', 'three'];

async function removeAll(browser, { restore = () => ({ json: { status: 'restored' } }) } = {}) {
  const restored = [];
  const feedback = [];
  const job = makeJob(JOB_ID, TEXT, { annotations: ['Tenant', 'lessee', 'renter'].map((word, i) => makeTag(TEXT, word, IDS[i], ['Lessee'])) });
  const app = await openApp(browser, ({ path, body }) => {
    if (path === `/enrich/${JOB_ID}`) return { json: job };
    if (path === '/feedback') { feedback.push(body); return { status: 201, json: {} }; }
    if (path.endsWith('/bulk-reject')) return { json: { updated_count: 3, rejected_ids: IDS } };
    const id = path.match(/annotations\/(\w+)\/restore$/)?.[1];
    if (!id) return undefined;
    const answer = restore(id);
    if (!answer.status) restored.push(id);
    return answer;
  }, { query: `?job=${JOB_ID}` });
  const { page, settled } = app;
  await page.locator('.annotation-span').first().waitFor();
  await settled();
  const start = async () => {
    await page.locator('.annotation-span[data-ann-id="one"]').click();
    await page.locator('#tooltip [data-remove-concept]').click();
    await page.locator('#tooltip .tag-remove-confirm button', { hasText: 'Remove' }).click();
    await page.locator('#undoToast').getByText('3 tags removed').waitFor();
  };
  const removed = () => page.locator('.annotation-span[data-state="rejected"]').count();
  return { ...app, restored, feedback, start, removed };
}

async function undoRestoresEveryTag(browser) {
  const { page, errors, start, restored, feedback, removed, settled } = await removeAll(browser);
  await page.evaluate(() => { _feedbackCache.two = 'up'; _noteCache.two = 'Good match'; });
  await start();
  assert.equal(await removed(), 3);
  await page.locator('#undoToast').getByRole('button', { name: 'Undo' }).click();
  await settled();
  assert.deepEqual(restored, IDS);
  assert.equal(await removed(), 0);
  assert.deepEqual(feedback.map(item => [item.annotation_id, item.rating, item.comment]), [['two', 'up', 'Good match']]);
  assert.deepEqual(errors, []);
}

async function partialUndoKeepsTheRest(browser) {
  let broken = true;
  const { page, errors, start, restored, removed, settled } = await removeAll(browser, {
    restore: id => (broken && id === 'two' ? { status: 500, json: {} } : { json: {} }),
  });
  await start();
  await page.locator('#undoToast').getByRole('button', { name: 'Undo' }).click();
  await page.locator('#undoToast').getByText('2 of 3 tags were not restored').waitFor();
  assert.equal(await removed(), 2);
  broken = false;
  await page.locator('#undoToast').getByRole('button', { name: 'Undo' }).click();
  await settled();
  assert.deepEqual(restored, IDS);
  assert.equal(await removed(), 0);
  assert.deepEqual(errors, []);
}

async function detailPanelOffersRestore(browser) {
  const { page, errors, start } = await removeAll(browser);
  await page.locator('.annotation-span[data-ann-id="one"]').click();
  await page.evaluate(() => renderDetailDismissBtn('one'));
  await start();
  assert.match(await page.locator('#detailDismissBtn').textContent(), /Restore tag/, 'the panel still offered to remove the tag');
  assert.equal(await page.locator('#detailBulkDismissBtn').evaluate(button => button.style.display), 'none');
  assert.deepEqual(errors, []);
}

run({ undoRestoresEveryTag, partialUndoKeepsTheRest, detailPanelOffersRestore });
