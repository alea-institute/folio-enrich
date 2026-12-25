// Driven by backend/tests/test_review_exits_browser.py.
const assert = require('node:assert/strict');
const { ORIGIN, openApp, makeJob, makeTag, run } = require('./page_harness.cjs');

const TEXT = 'The court dismissed the claim.';
const JOB = '44444444-4444-4444-8444-444444444444';
const OPERATION = '55555555-5555-4555-8555-555555555555';
const UNKNOWN = 'Your last change may not be saved. Check that tag again.';

function reviewJob(capability = {}) {
  return makeJob(JOB, TEXT, { annotations: [makeTag(TEXT, 'court', 'court', ['Court']), makeTag(TEXT, 'claim', 'claim', ['Claim'])] }, {
    review_export_revision: 1,
    review_capability: { is_review_set: true, enabled: true, can_write: true, ...capability },
  });
}

// Reload a review tab that still remembers an unsettled change; the server gives `answer` when asked about it.
async function reloadWithPendingChange(browser, answer, job = reviewJob()) {
  const app = await openApp(browser, ({ path }) => {
    if (path.endsWith('/cancel')) return answer;
    if (path === `/enrich/${JOB}`) return job ? { json: job } : { status: 404, json: { detail: 'Job not found' } };
  }, { query: '?new=1' });
  await app.page.evaluate(([jobId, operationId]) => {
    sessionStorage.setItem('folioPendingReviewOperation', JSON.stringify({ jobId, operationId }));
  }, [JOB, OPERATION]);
  await app.page.goto(`${ORIGIN}/?job=${JOB}`);
  await app.settled();
  return {
    ...app,
    dialogOpen: () => app.page.locator('#reviewSaveDialog').evaluate(el => el.open),
    pending: () => app.page.evaluate(() => sessionStorage.getItem('folioPendingReviewOperation')),
  };
}

async function lapsedAccessOpensTheJob(browser) {
  const app = await reloadWithPendingChange(browser, { status: 403, json: { detail: 'No access' } }, reviewJob({ can_write: false }));
  assert.equal(await app.dialogOpen(), false, 'the page is trapped behind the save dialog');
  await app.page.locator('#annotatedText [data-ann-id="court"]').first().waitFor();
  assert.equal(await app.page.locator('#reviewQueueMessage').textContent(), UNKNOWN);
  assert.equal(await app.page.locator('#reviewQueueAccess').isVisible(), true);
  assert.equal(await app.pending(), null);
  assert.deepEqual(app.errors, []);
}

async function missingJobOpensTheWorkspace(browser) {
  const app = await reloadWithPendingChange(browser, { status: 404, json: { detail: 'Job not found' } }, null);
  assert.equal(await app.dialogOpen(), false, 'the page is trapped behind the save dialog');
  await app.page.getByText('Job not found').waitFor();
  assert.equal(await app.pending(), null);
  await app.page.locator('#docInput').fill('The page works again');
  assert.deepEqual(app.errors, []);
}

async function reviewSetsOffOpensTheJob(browser) {
  const app = await reloadWithPendingChange(browser, { status: 409, json: { detail: 'Review sets are turned off' } }, reviewJob({ enabled: false }));
  assert.equal(await app.dialogOpen(), false, 'the page is trapped behind the save dialog');
  await app.page.getByText(UNKNOWN).waitFor();
  assert.equal(await app.pending(), null);
}

// A server that may still answer keeps the change pending, as before.
async function serverErrorKeepsTheChange(browser) {
  for (const status of [429, 503]) {
    const app = await reloadWithPendingChange(browser, { status, json: {} });
    assert.equal(await app.dialogOpen(), true);
    assert.equal(await app.page.locator('#reviewReload').isVisible(), true);
    assert.ok(await app.pending());
  }
}

async function keyboardCancelsExport(browser) {
  let release;
  const gate = new Promise(resolve => { release = resolve; });
  const { page, errors } = await openApp(browser, async ({ path }) => {
    if (path === `/enrich/${JOB}`) return { json: reviewJob() };
    if (path.endsWith('/review-export')) { await gate; return 'abort'; }
  }, { query: `?job=${JOB}` });
  await page.locator('#reviewExportButton[aria-disabled="false"]').focus();
  await page.keyboard.press('Enter');
  await page.locator('#reviewExportCancel').waitFor();
  for (let i = 0; i < 20 && await page.evaluate(() => document.activeElement.id) !== 'reviewExportCancel'; i += 1) {
    await page.keyboard.press('Shift+Tab');
  }
  await page.keyboard.press('Enter');
  await page.getByText('Export cancelled').waitFor();
  assert.equal(await page.evaluate(() => document.activeElement.id), 'reviewExportButton');
  release();
  assert.deepEqual(errors, []);
}

run({
  lapsedAccessOpensTheJob, missingJobOpensTheWorkspace, reviewSetsOffOpensTheJob, serverErrorKeepsTheChange,
  keyboardCancelsExport,
});
