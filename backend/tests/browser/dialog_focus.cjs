// Driven by backend/tests/test_dialog_focus_browser.py.
const assert = require('node:assert/strict');
const { openApp, run } = require('./page_harness.cjs');

const DIALOGS = {
  settingsModal: ['Settings', () => openSettings()],
  folioModal: ['FOLIO Ontology', () => { void openFolioModal(); }],
  ollamaWizardModal: ['Set Up Local LLM', () => openOllamaWizard()],
  syntheticModal: ['Generate Synthetic Legal Document', () => { void openSynthetic(); }],
  graphModal: [/.+/, () => { void openGraphModal('https://example.org/Lessee'); }],
};

async function open(browser) {
  const app = await openApp(browser, () => undefined);
  await app.settled();
  await app.page.locator('#docInput').focus();
  return app;
}

const focusedId = page => page.evaluate(() => document.activeElement.id);

async function everyDialogTakesAndReturnsFocus(browser) {
  const { page, errors, settled } = await open(browser);
  for (const [id, [name, show]] of Object.entries(DIALOGS)) {
    await page.evaluate(show);
    await settled();
    const dialog = page.getByRole('dialog', { name });
    assert.equal(await dialog.count(), 1, `${id} has no name or role`);
    assert.ok(await dialog.evaluate(element => element.contains(document.activeElement)), `${id} left focus behind it`);
    await page.keyboard.press('Escape');
    await page.locator(`#${id}`).waitFor({ state: 'hidden' });
    assert.equal(await focusedId(page), 'docInput', `${id} did not give focus back`);
  }
  assert.deepEqual(errors, []);
}

async function tabStaysInside(browser) {
  const { page, errors, settled } = await open(browser);
  await page.evaluate(() => openSettings());
  await settled();
  const inside = () => page.evaluate(() => Boolean(document.activeElement.closest('#settingsModal')));
  for (const key of ['Shift+Tab', 'Tab', ...Array(25).fill('Tab')]) {
    await page.keyboard.press(key);
    assert.ok(await inside(), `${key} left the dialog`);
  }
  assert.deepEqual(errors, []);
}

async function oneDialogLeadsToAnother(browser) {
  const { page, errors, settled } = await open(browser);
  await page.evaluate(() => openSettings());
  await settled();
  await page.getByRole('button', { name: /Manage FOLIO Ontology/ }).click();
  await settled();
  assert.ok(await page.evaluate(() => Boolean(document.activeElement.closest('#folioModal'))));
  await page.mouse.click(5, 5);
  await page.locator('#folioModal').waitFor({ state: 'hidden' });
  assert.equal(await focusedId(page), 'docInput');
  assert.deepEqual(errors, []);
}

run({ everyDialogTakesAndReturnsFocus, tabStaysInside, oneDialogLeadsToAnother });
