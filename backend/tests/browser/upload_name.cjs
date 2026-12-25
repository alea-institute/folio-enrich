// Driven by backend/tests/test_upload_name_browser.py.
const assert = require('node:assert/strict');
const { openApp, run } = require('./page_harness.cjs');

async function submittedName(browser, edit) {
  let body;
  const { page, errors } = await openApp(browser, ({ path, method, body: sent }) => {
    if (path === '/enrich' && method === 'POST') { body = typeof sent === 'string' ? JSON.parse(sent) : sent; return 'abort'; }
    return undefined;
  });
  page.on('dialog', dialog => dialog.accept());
  await page.locator('input[type=file]').first().setInputFiles({ name: 'lease.txt', mimeType: 'text/plain', buffer: Buffer.from('Tenant pays rent.') });
  await page.waitForFunction(() => document.getElementById('docInput').value === 'Tenant pays rent.');
  await page.locator('#docInput').focus();
  await edit(page.keyboard);
  await page.evaluate(() => { _llmBannerDismissed = true; void submitEnrichment(); });
  for (let i = 0; i < 50 && !body; i++) await page.waitForTimeout(50);
  assert.ok(body, 'nothing was submitted');
  assert.deepEqual(errors, []);
  return body;
}

async function replacedTextDropsTheName(browser) {
  const body = await submittedName(browser, async keyboard => {
    await keyboard.press('Control+A');
    await keyboard.insertText('Buyer accepts goods.');
  });
  assert.equal(body.content, 'Buyer accepts goods.');
  assert.equal(body.filename, undefined);
}

async function clearedTextDropsTheName(browser) {
  const body = await submittedName(browser, async keyboard => {
    await keyboard.press('Control+End');
    for (let i = 0; i < 'Tenant pays rent.'.length; i++) await keyboard.press('Backspace');
    await keyboard.insertText('Buyer accepts goods.');
  });
  assert.equal(body.filename, undefined);
}

async function editedTextKeepsTheName(browser) {
  const body = await submittedName(browser, async keyboard => {
    await keyboard.press('Control+End');
    await keyboard.insertText(' Monthly.');
  });
  assert.equal(body.content, 'Tenant pays rent. Monthly.');
  assert.equal(body.filename, 'lease.txt');
}

run({ replacedTextDropsTheName, clearedTextDropsTheName, editedTextKeepsTheName });
