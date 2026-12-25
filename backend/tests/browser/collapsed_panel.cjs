// Driven by backend/tests/test_collapsed_panel_browser.py.
const assert = require('node:assert/strict');
const { openApp, run } = require('./page_harness.cjs');

// The panel's own controls that can take focus right now.
const reachable = page => page.evaluate(() => [...document.querySelectorAll('.panel-left > .panel-header *, .panel-left > .panel-body *')]
  .filter(control => { control.focus({ preventScroll: true }); return document.activeElement === control; })
  .map(control => control.id || control.className));

async function collapsedPanelTakesNoFocus(browser) {
  const { page, errors, settled } = await openApp(browser, () => undefined);
  await settled();
  assert.ok((await reachable(page)).includes('docInput'));
  await page.evaluate(() => collapseLeftPanel());
  await page.waitForTimeout(700);  // two transitions of 0.2 s
  assert.deepEqual(await reachable(page), []);
  await page.evaluate(() => expandLeftPanel());
  await page.waitForTimeout(700);
  assert.ok((await reachable(page)).includes('docInput'));
  assert.deepEqual(errors, []);
}

run({ collapsedPanelTakesNoFocus });
