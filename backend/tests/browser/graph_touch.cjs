// Driven by backend/tests/test_graph_touch_browser.py.
const assert = require('node:assert/strict');
const { openApp, run } = require('./page_harness.cjs');

const node = id => ({ id, iri: `https://example.org/${id}`, label: id, branch: 'Event', depth: 0 });
const GRAPH = { focus: 'Lessee', focus_label: 'Lessee', nodes: ['Party', 'Lessee'].map(node), edges: [{ id: 'e', source: 'Party', target: 'Lessee', edge_type: 'subClassOf' }] };

async function openGraph(browser) {
  const { page, errors, settled } = await openApp(browser, ({ route }) => (route.request().url().includes('/graph') ? { json: GRAPH } : undefined), { viewport: { width: 390, height: 844 } });
  await settled();
  await page.evaluate(() => openGraphModal('https://example.org/Lessee'));
  await page.locator('.graph-node').first().waitFor();
  await page.waitForTimeout(500);
  const box = await page.locator('#graphViewport').boundingBox();
  const at = { x: Math.round(box.x + 60), y: Math.round(box.y + box.height - 160) };
  const place = () => page.evaluate(() => ({ ..._graphTransform }));
  return { page, errors, at, place };
}

async function touch(browser, page) {
  const session = await page.context().newCDPSession(page);
  await session.send('Emulation.setTouchEmulationEnabled', { enabled: true, maxTouchPoints: 2 });
  return (type, ...points) => session.send('Input.dispatchTouchEvent', { type, touchPoints: points.map(([x, y], id) => ({ x, y, id })) });
}

async function oneFingerMovesTheGraph(browser) {
  const { page, errors, at, place } = await openGraph(browser);
  const send = await touch(browser, page);
  const before = await place();
  await send('touchStart', [at.x, at.y]);
  for (const step of [20, 40, 60, 80]) await send('touchMove', [at.x + step, at.y - step]);
  await send('touchEnd');
  const after = await place();
  assert.ok(after.x - before.x > 50 && before.y - after.y > 50, `moved by ${after.x - before.x}, ${after.y - before.y}`);
  assert.equal(after.scale, before.scale);
  assert.deepEqual(errors, []);
}

async function twoFingersZoomTheGraph(browser) {
  const { page, errors, at, place } = await openGraph(browser);
  const send = await touch(browser, page);
  const before = await place();
  await send('touchStart', [at.x, at.y], [at.x + 40, at.y]);
  for (const step of [10, 20, 30, 40]) await send('touchMove', [at.x, at.y], [at.x + 40 + step, at.y]);
  await send('touchEnd');
  const after = await place();
  assert.ok(after.scale > before.scale * 1.5, `scale went from ${before.scale} to ${after.scale}`);
  assert.deepEqual(errors, []);
}

async function mouseStillMovesTheGraph(browser) {
  const { page, errors, at, place } = await openGraph(browser);
  const before = await place();
  await page.mouse.move(at.x, at.y);
  await page.mouse.down();
  await page.mouse.move(at.x + 50, at.y + 30, { steps: 4 });
  await page.mouse.up();
  await page.mouse.move(at.x + 200, at.y);
  const after = await place();
  assert.deepEqual([Math.round(after.x - before.x), Math.round(after.y - before.y)], [50, 30]);
  assert.deepEqual(errors, []);
}

run({ oneFingerMovesTheGraph, twoFingersZoomTheGraph, mouseStillMovesTheGraph });
