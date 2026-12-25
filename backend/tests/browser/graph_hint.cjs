// Driven by backend/tests/test_graph_hint_browser.py.
const assert = require('node:assert/strict');
const { openApp, run } = require('./page_harness.cjs');

const GRAPH = { focus: 'Rent', focus_label: 'Rent', nodes: [{ id: 'Rent', iri: 'https://example.org/Rent', label: 'Rent', branch: 'Event', depth: 0 }], edges: [] };

async function hint(browser, touch) {
  const { page, errors, settled } = await openApp(browser, ({ route }) => (route.request().url().includes('/graph') ? { json: GRAPH } : undefined),
    touch ? { viewport: { width: 390, height: 740 }, context: { hasTouch: true, isMobile: true } } : {});
  await settled();
  await page.evaluate(() => openGraphModal('https://example.org/Rent'));
  await page.locator('.graph-node').first().waitFor();
  const text = await page.locator('.graph-modal-legend').innerText();
  assert.deepEqual(errors, []);
  return text;
}

async function touchNamesGestures(browser) {
  const text = await hint(browser, true);
  assert.match(text, /Tap to expand.*Pinch to zoom/);
  assert.doesNotMatch(text, /Click|Scroll/);
}

async function mouseNamesClicks(browser) {
  const text = await hint(browser, false);
  assert.match(text, /Click to expand.*Scroll to zoom/);
  assert.doesNotMatch(text, /Tap|Pinch/);
}

run({ touchNamesGestures, mouseNamesClicks });
