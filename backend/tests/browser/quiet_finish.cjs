// A finished document stays still while the reader starts work. Driven by backend/tests/test_quiet_finish_browser.py.
const assert = require('node:assert/strict');
const { openApp, makeJob, makeTag, run } = require('./page_harness.cjs');

const ID = '00000000-0000-4000-8000-000000000001';
const TEXT = 'Tenant pays rent.';

async function finishRun(browser) {
  const job = makeJob(ID, TEXT, {
    annotations: [makeTag(TEXT, 'Tenant', 't1', ['Lessee'])],
    triples: [
      { id: 'a', subject: 'Tenant', predicate: 'pays', object: 'rent', subject_links: [{ entity_type: 'concept', label: 'Lessee' }] },
      { id: 'b', subject: 'It', predicate: 'is', object: 'due' },
    ],
  });
  const app = await openApp(browser, ({ method, path }) => {
    if (method === 'POST' && path === '/enrich') return { status: 202, json: { job_id: ID, status: 'pending', post_job: null } };
    if (path === `/enrich/${ID}/stream`) {
      return { contentType: 'text/event-stream', body: 'event: complete\ndata: {"status":"completed","total_annotations":1}\n\n' };
    }
    if (path === `/enrich/${ID}`) return { json: job };
    return undefined;
  });
  const { page } = app;
  await page.evaluate(() => { _llmBannerDismissed = true; });
  await page.locator('#docInput').fill(TEXT);
  await page.locator('#enrichBtn').click();
  await page.locator('.annotation-span').first().waitFor();
  await app.settled();
  return { ...app, loads: () => app.requests.filter(call => call.path === `/enrich/${ID}`).length };
}

async function focusStaysOnTheTag(browser) {
  const { page, errors, loads } = await finishRun(browser);
  await page.locator('.annotation-span').first().focus();
  await page.waitForTimeout(4600);
  assert.equal(await page.evaluate(() => document.activeElement.dataset.annId), 't1', 'a late redraw took the focus');
  assert.equal(loads(), 1, 'the finished job was loaded again');
  assert.deepEqual(errors, []);
}

async function triplesFilterStays(browser) {
  const { page } = await finishRun(browser);
  await page.locator('.tab[data-tab="triples"]').click();
  await page.locator('#tab-triples .filter-btn', { hasText: 'Unlinked' }).click();
  assert.equal(await page.locator('.triple-item:visible').count(), 1);
  await page.waitForTimeout(4600);
  assert.equal(await page.locator('.triple-item:visible').count(), 1, 'a late redraw reset the filter');
}

run({ focusStaysOnTheTag, triplesFilterStays });
