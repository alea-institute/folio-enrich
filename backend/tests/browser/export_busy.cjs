// Driven by backend/tests/test_export_busy_browser.py.
const assert = require('node:assert/strict');
const { openApp, makeJob, makeTag, run } = require('./page_harness.cjs');

const TEXT = 'Tenant pays rent.';
const JOB_ID = '11111111-1111-4111-8111-111111111111';

async function openExports(browser, answer) {
  const job = makeJob(JOB_ID, TEXT, { annotations: [makeTag(TEXT, 'Tenant', 'tag', ['Lessee'])] });
  const requests = [];
  const app = await openApp(browser, async ({ path, route }) => {
    if (path === `/enrich/${JOB_ID}`) return { json: job };
    if (path.includes('/export')) { requests.push(route.request().url()); return answer(); }
    return undefined;
  }, { query: `?job=${JOB_ID}` });
  await app.page.locator('.annotation-span').first().waitFor();
  await app.page.locator('.tab[data-tab="export"]').click();
  return { ...app, requests, json: app.page.locator('.export-btn').first() };
}

async function slowExportShowsProgress(browser) {
  let finish;
  const ready = new Promise(resolve => { finish = resolve; });
  const { page, errors, requests, json } = await openExports(browser, async () => { await ready; return { body: '{}', contentType: 'application/json' }; });
  await json.click();
  await json.getByText('Preparing…').waitFor();
  assert.equal(await json.getAttribute('aria-busy'), 'true');
  await json.click();
  const download = page.waitForEvent('download');
  finish();
  await download;
  await json.getByText('.json').waitFor();
  assert.equal(await json.getAttribute('aria-busy'), null);
  assert.equal(requests.length, 1, 'the second click asked again');
  assert.deepEqual(errors, []);
}

async function failedExportCanBeRetried(browser) {
  const { page, errors, requests, json } = await openExports(browser, () => ({ status: 500, json: { detail: 'no space' } }));
  page.on('dialog', dialog => dialog.accept());
  for (const count of [1, 2]) {
    const dialog = page.waitForEvent('dialog');
    await json.click();
    assert.match((await dialog).message(), /no space/);
    await page.waitForFunction(() => !document.querySelector('.export-btn[aria-busy]'));
    assert.equal(requests.length, count);
  }
  assert.deepEqual(errors, []);
}

async function failedExportGivesTheReason(browser) {
  const answers = [
    [{ status: 422, json: { detail: [{ loc: ['query', 'format'], msg: 'Unknown format' }] } }, 'Export failed: Unknown format'],
    [{ status: 400, json: {} }, 'Export failed: the server answered 400'],
    [{ status: 404, json: { detail: 'Job not found' } }, 'Export failed: Job not found'],
    [{ status: 429, json: { detail: 'Too many requests.' } }, 'Export failed: Too many requests. Try again in a minute.'],
    [{ status: 502, body: '<html>' }, 'Export failed: the server answered 502. Try again in a minute.'],
  ];
  let answer;
  const { page, errors, json } = await openExports(browser, () => answer);
  page.on('dialog', dialog => dialog.accept());
  for (const [reply, message] of answers) {
    answer = reply;
    const dialog = page.waitForEvent('dialog');
    await json.click();
    assert.equal((await dialog).message(), message);
    await page.waitForFunction(() => !document.querySelector('.export-btn[aria-busy]'));
  }
  assert.deepEqual(errors, []);
}

run({ failedExportGivesTheReason, slowExportShowsProgress, failedExportCanBeRetried });
