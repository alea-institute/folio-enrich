// Driven by backend/tests/test_small_contrast_browser.py.
const assert = require('node:assert/strict');
const { openApp, makeJob, makeTag, run } = require('./page_harness.cjs');
const { contrasts } = require('./contrast.cjs');

const TEXT = 'Rent is due.';
const JOB_ID = '11111111-1111-4111-8111-111111111111';

async function readable(browser, theme) {
  const tag = makeTag(TEXT, 'Rent', 'tag', ['Rent']);
  Object.assign(tag.concepts[0], { confidence: 0.4, branches: ['Objectives'] });
  const job = makeJob(JOB_ID, TEXT, { annotations: [tag] });
  const { page, errors, settled } = await openApp(browser, ({ path }) => {
    if (path === `/enrich/${JOB_ID}`) return { json: job };
    if (path === '/folio/update/status') return { status: 500, json: {} };
    return undefined;
  }, { query: `?job=${JOB_ID}` });
  await page.locator('.annotation-span').first().waitFor();
  await settled();
  await page.evaluate(name => setTheme(name), theme);
  await page.waitForTimeout(350);
  const found = [];
  const measure = async selector => {
    const parts = await contrasts(page, selector);
    assert.ok(parts.length, `nothing was measured for ${selector}`);
    found.push(...parts.map(part => ({ ...part, selector })));
  };
  await measure('.chip-gear, .chip-caret, .ont-caret');
  // The label is tinted with its branch color, so try every branch.
  await page.locator('.annotation-span').first().click();
  await page.waitForTimeout(350);
  await measure('#tooltip .tooltip-conf-num');
  const branches = await page.evaluate(() => [...document.styleSheets].flatMap(sheet => [...sheet.cssRules])
    .flatMap(rule => [...(rule.style || [])]).filter(name => name.startsWith('--branch-') && name !== '--branch-lightness'));
  for (const name of new Set(branches)) {
    await page.evaluate(token => {
      const label = document.querySelector('#tooltip .tooltip-branch');
      label.textContent = token;
      label.style.color = `var(${token})`;
      label.style.background = `color-mix(in srgb, var(${token}) 9%, transparent)`;
    }, name);
    await measure('#tooltip .tooltip-branch');
  }
  await page.keyboard.press('Escape');
  await page.locator('#chipAnnotations').click();
  await page.locator('.layer-chip[data-layer="pos"]').click();
  await page.waitForTimeout(350);
  if (!await page.locator('#annotationsPopover').isVisible()) await page.locator('#chipAnnotations').click();
  await measure('.layer-chip.active');
  await page.keyboard.press('Escape');
  await page.locator('#chipSystem').click();
  await page.evaluate(() => { document.getElementById('sysRowFolioManage').hidden = false; document.getElementById('sysRowFolioDetail').textContent = 'Loaded'; });
  await measure('.system-status-detail, .system-status-action');
  await page.keyboard.press('Escape');
  await page.evaluate(() => { void openFolioModal(); });
  await page.locator('#folioModalError').getByText('Failed').waitFor();
  await measure('#folioModalError');
  assert.deepEqual(found.filter(part => part.ratio < 4.5), [], theme);
  assert.deepEqual(errors, []);
}

const darkThemeIsReadable = browser => readable(browser, 'dark');
const lightThemeIsReadable = browser => readable(browser, 'light');
const mixedThemeIsReadable = browser => readable(browser, 'mixed');

run({ darkThemeIsReadable, lightThemeIsReadable, mixedThemeIsReadable });
