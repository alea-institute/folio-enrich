// Driven by backend/tests/test_graph_keys_browser.py.
const assert = require('node:assert/strict');
const { openApp, run } = require('./page_harness.cjs');

const node = (id, extra) => ({ id, iri: `https://example.org/${id}`, label: id, branch: 'Event', depth: 0, child_count: 2, ...extra });
const edge = (source, target) => ({ id: `${source}-${target}`, source, target, edge_type: 'subClassOf' });
const FAMILY = { focus: 'Lease', focus_label: 'Lease', nodes: [node('Lease', { is_focus: true }), node('Contract'), node('Deed'), node('Document')],
  edges: [edge('Document', 'Contract'), edge('Document', 'Deed'), edge('Contract', 'Lease')] };
const CHILDREN = Array.from({ length: 40 }, (_, i) => `Child ${i}`);

async function openGraph(browser, options) {
  const asked = [];
  const app = await openApp(browser, ({ route }) => {
    const url = decodeURIComponent(route.request().url());
    if (!url.includes('/graph')) return undefined;
    asked.push(url);
    return { json: url.includes('descendants_depth=1')
      ? { ...FAMILY, nodes: [node('Deed'), ...CHILDREN.map(id => node(id))], edges: CHILDREN.map(id => edge('Deed', id)) } : FAMILY };
  }, options);
  const { page } = app;
  await app.settled();
  await page.evaluate(() => { document.getElementById('docInput').focus(); void openGraphModal('https://example.org/Lease'); });
  await page.locator('.graph-node').nth(3).waitFor();
  const here = () => page.evaluate(() => document.activeElement.dataset.iriHash);
  // Tab reaches the graph once, at the concept it was opened for.
  const enter = async () => {
    await page.getByRole('button', { name: 'Close' }).last().focus();
    await page.keyboard.press('Tab');
    assert.equal(await here(), 'Lease');
  };
  return { ...app, asked, here, enter };
}

async function arrowsMoveBetweenConcepts(browser) {
  const { page, errors, here, enter } = await openGraph(browser);
  assert.equal(await page.locator('.graph-node[role="button"][tabindex="0"]').count(), 1);
  await enter();
  assert.ok(await page.locator('#graphKeyHint').isVisible(), 'the keys are not named');
  for (const [key, expected] of [['ArrowUp', 'Contract'], ['ArrowUp', 'Document'], ['ArrowUp', 'Document'], ['ArrowDown', /Contract|Deed/]]) {
    await page.keyboard.press(key);
    assert.match(await here(), new RegExp(expected), key);
  }
  assert.equal(await page.locator('.graph-node[tabindex="0"]').count(), 1);
  assert.deepEqual(errors, []);
}

async function enterExpandsAndKeepsFocus(browser) {
  const { page, errors, here, enter } = await openGraph(browser);
  await enter();
  await page.evaluate(() => document.querySelector('[data-iri-hash="Deed"]').focus());
  await page.keyboard.press('Enter');
  await page.locator('.graph-node').nth(40).waitFor();
  assert.equal(await here(), 'Deed');
  assert.deepEqual(errors, []);
}

async function aLargeGraphStaysReadable(browser) {
  const { page, errors, enter } = await openGraph(browser);
  await enter();
  await page.evaluate(() => document.querySelector('[data-iri-hash="Deed"]').focus());
  await page.keyboard.press('Enter');
  await page.locator('.graph-node').nth(40).waitFor();
  for (const key of [null, 'ArrowDown', 'ArrowRight', 'ArrowRight', 'ArrowRight']) {
    if (key) await page.keyboard.press(key);
    await page.waitForTimeout(450);
    const { box, frame } = await page.evaluate(() => {
      const [box, frame] = [document.activeElement, document.getElementById('graphViewport')].map(part => part.getBoundingClientRect().toJSON());
      return { box, frame };
    });
    assert.ok(box.height >= 24, `the focused concept is ${box.height}px tall`);
    assert.ok(box.left >= frame.left && box.right <= frame.right && box.top >= frame.top && box.bottom <= frame.bottom, 'the focused concept is out of view');
  }
  assert.deepEqual(errors, []);
}

async function aMouseClickLeavesTheView(browser) {
  const { page, errors } = await openGraph(browser);
  await page.waitForTimeout(450);
  await page.evaluate(() => { _graphExpandedNodes.add('Deed'); });  // so the click does not redraw
  await page.evaluate(() => { _graphTransform.scale = 0.4; applyGraphTransform(); });
  await page.locator('.graph-node', { hasText: 'Deed' }).click();
  assert.equal(await page.evaluate(() => _graphTransform.scale), 0.4);
  assert.deepEqual(errors, []);
}

async function aClickMovesTheTabStop(browser) {
  const { page, errors, here } = await openGraph(browser);
  await page.waitForTimeout(450);
  await page.locator('.graph-node.focus').click();
  await page.evaluate(() => { _graphExpandedNodes.add('Deed'); });  // so the click does not redraw
  await page.locator('.graph-node', { hasText: 'Deed' }).click();
  await page.keyboard.press('ArrowUp');
  assert.equal(await here(), 'Document');
  assert.deepEqual(await page.locator('.graph-node[tabindex="0"]').allTextContents(), ['Document+2']);
  assert.deepEqual(errors, []);
}

async function thePhoneShowsTheWholeHint(browser) {
  const { page, errors, enter } = await openGraph(browser, { viewport: { width: 390, height: 844 } });
  await enter();
  const [hint, map] = await Promise.all(['#graphKeyHint', '#graphMinimap'].map(part => page.locator(part).boundingBox()));
  assert.ok(hint.x + hint.width <= map.x || hint.y + hint.height <= map.y, 'the minimap covers the hint');
  assert.deepEqual(errors, []);
}

run({ aClickMovesTheTabStop, thePhoneShowsTheWholeHint, arrowsMoveBetweenConcepts, enterExpandsAndKeepsFocus, aLargeGraphStaysReadable, aMouseClickLeavesTheView });
