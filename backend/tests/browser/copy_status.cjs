// Driven by backend/tests/test_copy_status_browser.py.
const assert = require('node:assert/strict');
const { openApp, makeJob, makeTag, run } = require('./page_harness.cjs');

const TEXT = 'Tenant pays rent.';
const JOB_ID = '11111111-1111-4111-8111-111111111111';

async function copies(browser, clipboard, expected) {
  const job = makeJob(JOB_ID, TEXT, { annotations: [makeTag(TEXT, 'Tenant', 'tag', ['Lessee'])] });
  const { page, errors } = await openApp(browser, ({ path }) => {
    if (path === `/enrich/${JOB_ID}`) return { json: job };
    if (path.startsWith('/concepts/_')) return { json: { iri: 'https://example.org/Lessee', iri_hash: 'Lessee', label: 'Lessee', branch: 'Event', hierarchy_path: [], translations: {}, synonyms: [], related: [], examples: [], siblings: [], children: [], hierarchy_paths: [] } };
    return undefined;
  }, { query: `?job=${JOB_ID}` });
  await page.evaluate(kind => {
    const answers = { works: () => Promise.resolve(), refuses: () => Promise.reject(new Error('NotAllowed')) };
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: answers[kind] && { writeText: answers[kind] } });
  }, clipboard);
  await page.locator('.annotation-span').first().click();
  const iri = page.locator('[data-copy-detail-iri]');
  await iri.click();
  await page.waitForFunction(button => button.textContent !== 'Copy', await iri.elementHandle());
  assert.equal(await iri.textContent(), expected);
  await page.evaluate(() => { document.querySelector('.activity-log-wrapper').classList.remove('collapsed'); copyActivityLog(); });
  const log = page.locator('.btn-copy-log');
  await page.waitForFunction(() => document.querySelector('.btn-copy-log').textContent !== 'Copy');
  assert.equal(await log.textContent(), expected);
  assert.deepEqual(errors, []);
}

const copyingWorks = browser => copies(browser, 'works', 'Copied!');
const refusedCopySaysSo = browser => copies(browser, 'refuses', 'Copy failed');
const missingClipboardSaysSo = browser => copies(browser, 'missing', 'Copy failed');

run({ copyingWorks, refusedCopySaysSo, missingClipboardSaysSo });
