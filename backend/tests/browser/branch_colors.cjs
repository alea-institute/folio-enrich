// Driven by backend/tests/test_branch_colors_browser.py.
const assert = require('node:assert/strict');
const { openApp, run } = require('./page_harness.cjs');
const { contrasts } = require('./contrast.cjs');

const LABELS = '.concept-name, .concept-group-header, #tooltip .multi-pill-branch, #tooltip .tooltip-branch';

async function openDemo(browser, theme, query) {
  const app = await openApp(browser, () => undefined, { query });
  const { page } = app;
  await page.locator('.annotation-span').first().waitFor();
  await page.evaluate(name => setTheme(name), theme);
  // Prefer words with several branches: their popover shows one color for each.
  const several = page.locator('.annotation-span.multi-branch');
  await (await several.count() ? several : page.locator('.annotation-span')).first().click();
  await page.locator('#tooltip.visible').locator('.multi-pill-branch, .tooltip-branch').first().waitFor();
  return app;
}

async function readable(browser, theme, query = '?demo=complaint') {
  const { page, errors } = await openDemo(browser, theme, query);
  const popover = await contrasts(page, LABELS);
  await page.keyboard.press('Escape');
  // The flat list needs no concept lookups, and colors every name by its branch.
  await page.evaluate(() => {
    activateTab(document.querySelector('.tab[data-tab="concepts"]'), 'concepts');
    _renderConceptsFlatFallback(accumulatedAnnotations, document.getElementById('conceptsList'));
  });
  const list = await contrasts(page, LABELS);
  assert.ok(popover.length && list.length, 'nothing was measured');
  assert.deepEqual([...popover, ...list].filter(item => item.ratio < 4.5).slice(0, 5), [], `${theme} theme`);
  assert.deepEqual(errors, []);
}

const mixedThemeIsReadable = browser => readable(browser, 'mixed');
const lightThemeIsReadable = browser => readable(browser, 'light');
const darkThemeIsReadable = browser => readable(browser, 'dark');
const canonIsReadableInDark = browser => readable(browser, 'dark', '?demo=nativity&ontology=canon');
const canonIsReadableInMixed = browser => readable(browser, 'mixed', '?demo=nativity&ontology=canon');

async function colorsFollowAThemeChange(browser) {
  const { page, errors } = await openDemo(browser, 'dark', '?demo=complaint');
  await page.evaluate(() => setTheme('light'));
  assert.deepEqual((await contrasts(page, LABELS)).filter(item => item.ratio < 4.5), [], 'an open popover kept the dark theme\'s colors');
  assert.deepEqual(errors, []);
}

run({
  mixedThemeIsReadable, lightThemeIsReadable, darkThemeIsReadable,
  canonIsReadableInDark, canonIsReadableInMixed, colorsFollowAThemeChange,
});
