// Driven by backend/tests/test_phone_layout_browser.py.
const assert = require('node:assert/strict');
const { openApp, run } = require('./page_harness.cjs');

const PHONE = { width: 390, height: 844 };
const TABS = ['concepts', 'triples', 'metadata', 'individuals', 'properties', 'propositions', 'export', 'insights', 'annotated'];

async function openDemo(browser, viewport, options = {}) {
  const app = await openApp(browser, () => undefined, { viewport, query: '?demo=contract', ...options });
  await app.page.locator('#annotatedText .annotation-span').first().waitFor();
  await app.settled();
  return app;
}

// Whatever sticks out past the right edge and cannot be scrolled to in its own box.
const cutOff = page => page.evaluate(() => {
  const main = document.getElementById('mainLayout');
  const wide = [document.documentElement, main].filter(el => el.scrollWidth > el.clientWidth + 1).map(el => el.id || el.tagName);
  const shown = selector => { const el = document.querySelector(selector); return el.checkVisibility({ visibilityProperty: true }) ? el : null; };
  const outside = ['.panel-left', '.panel-right', '.panel-detail', '.header-right'].filter(selector => {
    const box = shown(selector)?.getBoundingClientRect();
    return box && box.width > 1 && (box.right > innerWidth + 1 || box.left < -1);
  });
  return [...wide, ...outside];
});

async function nothingIsCutOff(browser) {
  for (const viewport of [PHONE, { width: 768, height: 1024 }, { width: 900, height: 800 }]) {
    const { page, errors } = await openDemo(browser, viewport);
    for (const tab of TABS) {
      await page.locator(`.tab[data-tab="${tab}"]`).click();
      assert.deepEqual(await cutOff(page), [], `${viewport.width}px ${tab}`);
    }
    await page.locator('#detailToggleBtn').click();
    await page.waitForTimeout(400);  // the column transition
    assert.deepEqual(await cutOff(page), [], `${viewport.width}px with details`);
    assert.deepEqual(errors, []);
  }
}

const resultsTop = page => page.locator('.panel-right').evaluate(el => el.getBoundingClientRect().top - document.querySelector('header').offsetHeight);

async function resultsComeIntoViewOnce(browser) {
  const { page } = await openDemo(browser, PHONE);
  assert.ok(Math.abs(await resultsTop(page)) < 2, 'results are in view');
  await page.locator('#mainLayout').evaluate(el => { el.scrollTop = 0; });
  assert.equal(await page.locator('#uploadZone').isVisible(), true);
  await page.evaluate(() => renderResults(currentJob));
  assert.ok(await resultsTop(page) > 300, 'a repeated render leaves the reader in place');
}

async function popoverFitsTheScreen(browser) {
  const { page } = await openDemo(browser, { width: 320, height: 568 });
  await page.evaluate(() => {
    const span = document.querySelector('#annotatedText .annotation-span');
    const second = structuredClone(_annotationDataById[span.dataset.annId]);
    second.concepts[0].folio_iri += '-second';
    _annotationDataById.second = second;
    span.dataset.annIds = JSON.stringify([span.dataset.annId, 'second']);
    span.dataset.multiCount = '2';
  });
  const tag = page.locator('#annotatedText .annotation-span').first();
  await tag.click();
  await page.locator('#tooltip.visible .multi-pill').nth(1).waitFor();
  await page.waitForTimeout(100);  // the popover is placed in the next frame
  const outside = await page.evaluate(() => [...document.querySelectorAll('#tooltip, #tooltip .multi-pill, #tooltip button')]
    .filter(el => el.checkVisibility() && (el.getBoundingClientRect().right > innerWidth || el.getBoundingClientRect().left < 0))
    .map(el => el.id || el.className));
  assert.deepEqual(outside, []);
}

async function longNamesWrapInThePopover(browser) {
  for (const viewport of [{ width: 320, height: 568 }, PHONE, { width: 1400, height: 900 }]) {
    const { page } = await openDemo(browser, viewport, { query: '?demo=lease' });
    const name = "Employer's Failure to Obtain Workers' Compensation Insurance Policy";
    const id = await page.evaluate(label => currentJob.result.annotations.find(item => item.concepts[0]?.folio_label === label).id, name);
    await page.locator(`#annotatedText [data-ann-id="${id}"]`).first().click();
    await page.locator('#tooltip.visible').getByText(name).waitFor();
    await page.waitForTimeout(100);  // the popover is placed in the next frame
    const outside = await page.evaluate(() => {
      const tooltip = document.getElementById('tooltip');
      const { left, right } = tooltip.getBoundingClientRect();
      const words = document.createTreeWalker(tooltip, NodeFilter.SHOW_TEXT);
      const found = [];
      while (words.nextNode()) {
        const range = document.createRange();
        range.selectNodeContents(words.currentNode);
        const box = range.getBoundingClientRect();
        if (box.width && (box.left < left || box.right > right)) found.push(words.currentNode.textContent);
      }
      return found;
    });
    assert.deepEqual(outside, [], `${viewport.width}px`);
  }
}

async function tappedTagStaysVisible(browser) {
  const { page } = await openDemo(browser, PHONE);
  const tag = page.locator('#annotatedText .annotation-span').nth(6);
  await tag.click();
  await page.locator('#tooltip.visible').waitFor();
  const detail = page.locator('#panelDetail');
  assert.equal(await detail.isVisible(), false, 'the detail sheet covers the text');
  await page.locator('#detailToggleBtn').click();
  assert.equal(await detail.isVisible(), true);
  assert.notEqual(await page.locator('#detailContent').evaluate(el => el.style.display), 'none');
  await page.locator('#detailToggleBtn').click();
  assert.equal(await detail.isVisible(), false);
}

async function inputCollapsesByTouch(browser) {
  const { page } = await openDemo(browser, PHONE, { context: { hasTouch: true } });
  await page.locator('#mainLayout').evaluate(el => { el.scrollTop = 0; });
  await page.locator('.left-edge-handle').tap();
  assert.equal(await page.locator('#docInput').isVisible(), false);
  await page.locator('.left-collapse-strip').tap();
  assert.equal(await page.locator('#docInput').isVisible(), true);
}

async function desktopKeepsItsColumns(browser) {
  const { page } = await openDemo(browser, { width: 1400, height: 900 });
  await page.locator('#annotatedText .annotation-span').nth(6).click();
  await page.waitForTimeout(400);
  const tops = await page.evaluate(() => ['.panel-left', '.panel-right', '.panel-detail'].map(s => document.querySelector(s).getBoundingClientRect().top));
  assert.deepEqual(tops, [48, 48, 48]);
  assert.equal(await page.locator('#uploadZone').isVisible(), true);
}

run({ nothingIsCutOff, resultsComeIntoViewOnce, popoverFitsTheScreen, longNamesWrapInThePopover, tappedTagStaysVisible, inputCollapsesByTouch, desktopKeepsItsColumns });
