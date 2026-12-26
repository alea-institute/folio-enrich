// Driven by backend/tests/test_print_document_browser.py.
const assert = require('node:assert/strict');
const { openApp, makeJob, makeTag, run } = require('./page_harness.cjs');

const JOB = '55555555-5555-4555-8555-555555555555';
const PARAGRAPHS = 120;
const text = Array.from({ length: PARAGRAPHS }, (_, i) => `${i + 1}. The tenant pays the rent for month ${i + 1}.`).join('\n\n');

async function openJob(browser, { theme = 'light', viewport } = {}) {
  const job = makeJob(JOB, text, { annotations: [makeTag(text, 'tenant', 'a1', ['Tenant'])] });
  const app = await openApp(browser, call => call.path === `/enrich/${JOB}` ? { json: job } : undefined,
    { query: `?job=${JOB}`, ...(viewport && { viewport }) });
  await app.page.locator('#annotatedText .annotation-span').waitFor();
  await app.page.evaluate(name => setTheme(name), theme);
  await app.settled();
  return app;
}

const sheets = async page => (await page.pdf({ format: 'Letter' })).toString('latin1').match(/\/Type\s*\/Page\b/g).length;

async function printsWholeDocument(browser, viewport) {
  const { page, errors } = await openJob(browser, { viewport });
  // Each paragraph and the blank line after it take two lines of about 23 px on a sheet of 1056 px.
  assert.ok(await sheets(page) >= 5, `only ${await sheets(page)} sheets`);
  await page.emulateMedia({ media: 'print' });
  for (const control of ['header', '.panel-left', '.panel-right > .tabs', '#panelDetail', '#tooltip']) {
    assert.equal(await page.locator(control).first().isVisible(), false, control);
  }
  assert.equal(await page.locator('#annotatedText').isVisible(), true);
  assert.deepEqual(errors, []);
}

async function printsPropositionsWholeDocument(browser) {
  const { page } = await openJob(browser);
  await page.locator('#tabbtn-propositions').click();
  await page.locator('#propositionDocument').getByText('month 120.').waitFor();
  assert.ok(await sheets(page) >= 5, `only ${await sheets(page)} sheets`);
}

async function printsInLightTheme(browser) {
  const { page } = await openJob(browser, { theme: 'dark' });
  await page.evaluate(() => {
    window.themes = [];
    const note = () => window.themes.push(document.documentElement.getAttribute('data-theme'));
    window.addEventListener('beforeprint', note);
    window.addEventListener('afterprint', note);
  });
  await page.evaluate(() => { window.dispatchEvent(new Event('beforeprint')); window.dispatchEvent(new Event('afterprint')); });
  assert.deepEqual(await page.evaluate(() => window.themes), ['light', 'dark']);
  assert.equal(await page.evaluate(() => localStorage.getItem('theme')), 'dark');
}

run({
  printsWholeDocument,
  printsWholeDocumentFromPhone: browser => printsWholeDocument(browser, { width: 390, height: 844 }),
  printsPropositionsWholeDocument,
  printsInLightTheme,
});
