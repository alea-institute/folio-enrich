// Driven by backend/tests/test_folio_update_browser.py.
const assert = require('node:assert/strict');
const { openApp, run } = require('./page_harness.cjs');

const STATUS = { update: { update_available: true }, owl_cache: { has_previous_version: true }, folio_stats: { concept_count: 5 } };

async function openDialog(browser, answers) {
  const app = await openApp(browser, ({ path }) => {
    const action = path.match(/^\/folio\/update\/(\w+)$/)?.[1];
    if (action) return answers[action] || { json: STATUS };
    if (path === '/settings') return { json: {} };
    return undefined;
  });
  await app.settled();
  await app.page.evaluate(() => openFolioModal());
  await app.settled();
  return app;
}

const refused = { status: 403, json: { detail: 'Admin only' } };

async function refusedCheckIsNotUpToDate(browser) {
  const { page, errors, settled } = await openDialog(browser, { check: refused });
  await page.locator('#btnFolioCheck').click();
  await settled();
  assert.equal(await page.locator('#infoToast').count(), 0, 'a refused check announced a result');
  assert.equal(await page.locator('#folioModalError').innerText(), 'Check failed: Admin only on this server');
  assert.equal(await page.locator('#btnFolioCheck').isEnabled(), true);
  assert.deepEqual(errors, []);
}

async function failedCheckIsNotUpToDate(browser) {
  const check = { json: { update_available: false, status: { error: 'github.com did not answer' } } };
  const { page, errors, settled } = await openDialog(browser, { check });
  await page.locator('#btnFolioCheck').click();
  await settled();
  assert.equal(await page.locator('#infoToast').count(), 0, 'a failed check announced a result');
  assert.equal(await page.locator('#folioModalError').innerText(), 'Check failed: github.com did not answer');
  assert.deepEqual(errors, []);
}

async function refusedApplyRestoresTheButton(browser) {
  const { page, errors, settled } = await openDialog(browser, { apply: refused });
  await page.locator('#btnFolioApply').click();
  await settled();
  assert.equal(await page.locator('#btnFolioApply').innerText(), 'Apply Update');
  assert.equal(await page.locator('#btnFolioApply').isEnabled(), true);
  assert.equal(await page.locator('#folioModalError').innerText(), 'Apply failed: Admin only on this server');
  assert.deepEqual(errors, []);
}

async function refusedRollbackSaysSo(browser) {
  const { page, errors, settled } = await openDialog(browser, { rollback: refused });
  await page.locator('#btnFolioRollback').click();
  await page.locator('#btnFolioRollback').click();
  await settled();
  assert.equal(await page.locator('#btnFolioRollback').innerText(), 'Rollback');
  assert.equal(await page.locator('#folioModalError').innerText(), 'Rollback failed: Admin only on this server');
  assert.deepEqual(errors, []);
}

async function statusFailureStopsLoading(browser) {
  const { page, errors } = await openDialog(browser, { status: { status: 500, json: {} } });
  assert.equal(await page.locator('#folioModalStatusText').innerText(), 'Status unavailable');
  assert.equal(await page.locator('#folioModalError').innerText(), 'Failed to fetch status');
  assert.deepEqual(errors, []);
}

async function successStillAnnounces(browser) {
  const { page, errors } = await openDialog(browser, {
    check: { json: { update_available: false, status: {} } },
    apply: { json: { applied: true, reload_stats: { concepts_before: 5, concepts_after: 7 } } },
  });
  await page.locator('#btnFolioCheck').click();
  await page.locator('#infoToast').getByText('FOLIO ontology is up to date').waitFor();
  await page.locator('#btnFolioApply').click();
  await page.locator('#infoToast').getByText('FOLIO updated: 7 concepts (+2)').waitFor();
  assert.deepEqual(errors, []);
}

run({
  refusedCheckIsNotUpToDate, failedCheckIsNotUpToDate, refusedApplyRestoresTheButton,
  refusedRollbackSaysSo, statusFailureStopsLoading, successStillAnnounces,
});
