// Driven by backend/tests/test_graph_phone_browser.py.
const assert = require('node:assert/strict');
const { openApp, run } = require('./page_harness.cjs');

const LABEL = 'Rules of Civil Procedure Governing Interlocutory Appeals';
const GRAPH = { focus: 'Rules', focus_label: LABEL, nodes: [{ id: 'Rules', iri: 'https://example.org/Rules', label: LABEL, branch: 'Event', depth: 0 }], edges: [] };

async function everythingFits(browser, width) {
  const { page, errors, settled } = await openApp(browser, ({ route }) => (route.request().url().includes('/graph') ? { json: GRAPH } : undefined), { viewport: { width, height: 740 } });
  await settled();
  await page.evaluate(() => openGraphModal('https://example.org/Rules'));
  await page.locator('.graph-node').first().waitFor();
  const outside = await page.locator('.graph-modal-header > *, .graph-legend-item').evaluateAll(all => all
    .filter(part => part.getBoundingClientRect().right > innerWidth || part.getBoundingClientRect().left < 0)
    .map(part => part.textContent.trim()));
  assert.deepEqual(outside, []);
  assert.ok((await page.locator('#graphViewport').boundingBox()).height > 400, 'the graph lost its room');
  await page.getByRole('button', { name: 'Close' }).last().click();
  await page.locator('#graphModal.visible').waitFor({ state: 'detached' });
  assert.deepEqual(errors, []);
}

const phoneCanCloseTheGraph = browser => everythingFits(browser, 390);
const narrowPhoneCanCloseTheGraph = browser => everythingFits(browser, 320);

run({ phoneCanCloseTheGraph, narrowPhoneCanCloseTheGraph });
