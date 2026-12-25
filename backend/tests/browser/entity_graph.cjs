// Driven by backend/tests/test_entity_graph_browser.py.
const assert = require('node:assert/strict');
const { openApp, run } = require('./page_harness.cjs');

const node = id => ({ id, iri: `https://example.org/${id}`, label: id, branch: 'Event', depth: 0 });
const graph = (focus, ...others) => ({ focus: focus, focus_label: focus, nodes: [focus, ...others].map(node), edges: others.map(id => ({ id: `${focus}-${id}`, source: focus, target: id, edge_type: 'subClassOf' })) });

async function openGraphs(browser, answer) {
  const app = await openApp(browser, ({ path, route }) => {
    const url = decodeURIComponent(route.request().url());
    return url.includes('/graph') ? answer(url) : undefined;
  });
  await app.settled();
  return { ...app, title: app.page.locator('#graphModalTitle'), nodes: app.page.locator('.graph-node'), stats: app.page.locator('#graphStats'), descendants: app.page.locator('#graphDescBtn') };
}

function gate() {
  let open;
  const opened = new Promise(resolve => { open = resolve; });
  return { open, opened };
}

async function newestGraphStays(browser) {
  const slow = gate();
  const { page, title, nodes } = await openGraphs(browser, async url => {
    if (url.includes('Lessee')) { await slow.opened; return { json: graph('Lessee') }; }
    return { json: graph('Lessor') };
  });
  await page.evaluate(() => { void openGraphModal('https://example.org/Lessee'); closeGraphModal(); void openGraphModal('https://example.org/Lessor'); });
  await nodes.getByText('Lessor').waitFor();
  const late = page.waitForResponse(response => response.url().includes('Lessee'));
  slow.open();
  await late;
  await page.waitForTimeout(300);
  assert.equal(await title.textContent(), 'Entity Graph: Lessor');
  assert.deepEqual(await nodes.allTextContents(), ['Lessor']);
}

async function failedDescendantsKeepTheButton(browser) {
  let fail = true;
  const { page, nodes, stats, descendants } = await openGraphs(browser, url => {
    if (url.includes('descendants_depth=0')) return { json: graph('Lessee') };
    return fail ? { status: 500, json: {} } : { json: graph('Lessee', 'Subtenant') };
  });
  await page.evaluate(() => openGraphModal('https://example.org/Lessee'));
  await nodes.first().waitFor();
  await descendants.click();
  await stats.getByText('Descendants did not load. Try again.').waitFor();
  assert.equal(await descendants.textContent(), 'Show Descendants');
  fail = false;
  await descendants.click();
  await nodes.getByText('Subtenant').waitFor();
  assert.equal(await descendants.textContent(), 'Hide Descendants');
}

async function failedExpansionCanBeRetried(browser) {
  let fail = true;
  const { page, nodes, stats } = await openGraphs(browser, url => {
    if (url.includes('ancestors_depth=5')) return { json: graph('Lessee', 'Party') };
    return fail ? { status: 500, json: {} } : { json: graph('Party', 'Buyer') };
  });
  await page.evaluate(() => openGraphModal('https://example.org/Lessee'));
  await page.evaluate(() => handleGraphNodeClick('Party'));
  await stats.getByText('Related concepts did not load. Try again.').waitFor();
  fail = false;
  await page.evaluate(() => handleGraphNodeClick('Party'));
  await nodes.getByText('Buyer').waitFor();
  assert.match(await stats.textContent(), /3 nodes/);
}

async function doubleClickMovesToThatConcept(browser) {
  const slow = gate();
  const { page, errors, title, nodes } = await openGraphs(browser, async url => {
    if (url.includes('descendants_depth=1')) { await slow.opened; return { json: graph('Contract', 'Sublease', 'License') }; }
    return { json: url.includes('Contract') ? graph('Contract', 'Deed') : graph('Lease', 'Contract') };
  });
  await page.evaluate(() => { void openGraphModal('https://example.org/Lease'); });
  await nodes.getByText('Contract').dblclick();
  await nodes.getByText('Deed').waitFor();
  slow.open();
  await page.waitForTimeout(300);
  assert.equal(await title.textContent(), 'Entity Graph: Contract');
  assert.deepEqual(await nodes.allTextContents(), ['Contract', 'Deed']);
  assert.deepEqual(errors, []);
}

// Expanding a concept redraws the graph, and the concept moves away from the pointer.
async function doubleClickAcrossARedraw(browser, duringSecondClick) {
  const slow = gate();
  const children = Array.from({ length: 30 }, (_, i) => `Child ${i}`);
  const { page, errors, title, nodes } = await openGraphs(browser, async url => {
    if (url.includes('descendants_depth=1')) { await slow.opened; return { json: graph('Contract', ...children) }; }
    return { json: url.includes('Contract') ? graph('Contract', 'Deed') : graph('Lease', 'Contract') };
  });
  await page.evaluate(() => { void openGraphModal('https://example.org/Lease'); });
  await nodes.getByText('Contract').waitFor();
  await page.waitForTimeout(450);  // The graph slides into place.
  const box = await nodes.getByText('Contract').boundingBox();
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down({ clickCount: 1 });
  await page.mouse.up({ clickCount: 1 });
  if (duringSecondClick) await page.mouse.down({ clickCount: 2 });
  slow.open();
  if (duringSecondClick) await page.waitForTimeout(300);
  else {
    await nodes.getByText('Child 29').waitFor();
    await page.mouse.down({ clickCount: 2 });
  }
  await page.mouse.up({ clickCount: 2 });
  await nodes.getByText('Deed').waitFor();
  assert.equal(await title.textContent(), 'Entity Graph: Contract');
  assert.deepEqual(await nodes.allTextContents(), ['Contract', 'Deed']);
  assert.deepEqual(errors, []);
}

const aRedrawBetweenTheClicks = browser => doubleClickAcrossARedraw(browser, false);
const aRedrawDuringTheSecondClick = browser => doubleClickAcrossARedraw(browser, true);

run({
  newestGraphStays, failedDescendantsKeepTheButton, failedExpansionCanBeRetried, doubleClickMovesToThatConcept,
  aRedrawBetweenTheClicks, aRedrawDuringTheSecondClick,
});
