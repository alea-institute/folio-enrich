// Driven by backend/tests/test_synthetic_cancel_browser.py.
const assert = require('node:assert/strict');
const { openApp, run } = require('./page_harness.cjs');

async function openGenerator(browser) {
  const waiting = [];
  const asked = [];
  const submitted = [];
  const app = await openApp(browser, ({ path, body }) => {
    if (path === '/synthetic/types') return { json: { types: { Contracts: ['Lease', 'NDA'], Pleadings: ['Complaint'] } } };
    if (path === '/enrich') { submitted.push(body.content); return { status: 500, json: {} }; }
    if (path !== '/synthetic') return undefined;
    asked.push(body.doc_type);
    return new Promise(resolve => waiting.push(text => resolve({ json: { document: text } })));
  });
  const { page, settled } = app;
  await settled();
  const open = async () => {
    await page.evaluate(() => { _llmBannerDismissed = true; void openSynthetic(); });
    await page.locator('.doc-type-category').first().waitFor();
  };
  await open();
  return { ...app, waiting, asked, submitted, open };
}

const generate = page => page.locator('#generateBtn').click();
const until = async (list, count) => { while (list.length < count) await new Promise(resolve => setTimeout(resolve, 20)); };

async function leaveWhileGenerating(browser, leave) {
  const { page, errors, waiting, submitted, settled } = await openGenerator(browser);
  await page.locator('.doc-type-category').first().click();
  await page.locator('.doc-type-subtype', { hasText: 'Lease' }).click();
  await generate(page);
  await until(waiting, 1);
  await leave(page);
  await page.locator('#docInput').fill('My own document');
  waiting[0]('GENERATED');
  await settled();
  assert.equal(await page.locator('#docInput').inputValue(), 'My own document');
  assert.deepEqual(submitted, []);
  assert.equal(await page.locator('#generateBtn').innerText(), 'Generate & Annotate');
  assert.deepEqual(errors, []);
}

const cancelStopsTheDocument = browser => leaveWhileGenerating(browser,
  page => page.locator('#syntheticModal').getByRole('button', { name: 'Cancel' }).click());

const clickOutsideStopsTheDocument = browser => leaveWhileGenerating(browser, page => page.mouse.click(5, 5));

async function onlyTheChosenTypeCounts(browser) {
  const { page, errors, asked, open } = await openGenerator(browser);
  const alerts = [];
  page.on('dialog', dialog => { alerts.push(dialog.message()); void dialog.accept(); });
  await page.locator('.doc-type-category').first().click();
  await generate(page);
  await page.waitForTimeout(200);
  assert.deepEqual([asked, alerts], [[], ['Please select a document type first.']], 'opening a category chose it');
  await page.locator('.doc-type-subtype', { hasText: 'Lease' }).click();
  await page.locator('#syntheticModal').getByRole('button', { name: 'Cancel' }).click();
  await open();
  await generate(page);
  await page.waitForTimeout(200);
  assert.deepEqual([asked, alerts.length], [[], 2], 'a choice the list no longer shows was used');
  assert.deepEqual(errors, []);
}

async function generatedDocumentStillRuns(browser) {
  const { page, errors, waiting, asked, submitted, settled } = await openGenerator(browser);
  await page.locator('.doc-type-category').first().click();
  await page.locator('.doc-type-subtype', { hasText: 'NDA' }).click();
  await generate(page);
  await until(waiting, 1);
  waiting[0]('GENERATED');
  await until(submitted, 1);
  await settled();
  assert.deepEqual([asked, submitted], [['NDA'], ['GENERATED']]);
  assert.equal(await page.locator('#syntheticModal').isVisible(), false);
  assert.deepEqual(errors, []);
}

run({ cancelStopsTheDocument, clickOutsideStopsTheDocument, onlyTheChosenTypeCounts, generatedDocumentStillRuns });
