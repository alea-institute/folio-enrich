// Driven by backend/tests/test_demo_choice_browser.py.
const assert = require('node:assert/strict');
const { ORIGIN, openApp, run } = require('./page_harness.cjs');

async function openDemos(browser, query = '') {
  const app = await openApp(browser, () => undefined, { query });
  await app.settled();
  const { page } = app;
  if (!await page.evaluate(() => demoModeOn)) await page.evaluate(() => toggleDemoMode());
  // Hold one demo's file until the test lets it go.
  const hold = async slug => {
    let release;
    const gate = new Promise(resolve => { release = resolve; });
    await page.route(`${ORIGIN}/static/demos/${slug}.json`, async route => { await gate; await route.fallback(); });
    return release;
  };
  return { ...app, hold };
}

const status = page => page.locator('#statusText').innerText();

async function lastDemoWins(browser) {
  const { page, errors, hold } = await openDemos(browser);
  const releaseMotion = await hold('motion');
  await page.evaluate(() => { loadSample('complaint'); loadSample('motion'); });
  await page.waitForTimeout(400);
  releaseMotion();
  await page.locator('#statusText').getByText('Motion').waitFor();
  assert.match(page.url(), /demo=motion/);
  assert.deepEqual(errors, []);
}

async function slowDemoGivesWayToAnotherChoice(browser) {
  const { page, errors, hold } = await openDemos(browser);
  const release = await hold('complaint');
  await page.evaluate(() => { loadSample('complaint'); loadSample('narr_pi'); });
  const chosen = await page.locator('#docInput').inputValue();
  assert.ok(chosen.length > 20);
  release();
  await page.waitForTimeout(500);
  assert.equal(await page.locator('#docInput').inputValue(), chosen);
  assert.equal(await page.locator('.annotation-span').count(), 0);
  assert.deepEqual(errors, []);
}

async function sampleTextDropsTheOldDemo(browser) {
  const { page, errors } = await openDemos(browser, '?demo=complaint');
  await page.locator('.annotation-span').first().waitFor();
  await page.evaluate(() => loadSample('narr_pi'));
  assert.equal(await page.locator('.annotation-span').count(), 0, 'the old demo\'s results stayed beside new text');
  assert.equal(await status(page), 'Ready');
  assert.doesNotMatch(page.url(), /demo=/);
  assert.deepEqual(errors, []);
}

async function failedDemoDropsTheOldDemo(browser) {
  const { page, errors } = await openDemos(browser, '?demo=complaint');
  await page.locator('.annotation-span').first().waitFor();
  await page.route(`${ORIGIN}/static/demos/lease.json`, route => route.fulfill({ status: 500, body: '' }));
  await page.evaluate(() => loadSample('lease'));
  await page.getByText('Demo unavailable').waitFor();
  assert.match(await page.locator('#docInput').inputValue(), /lease/i);
  assert.equal(await page.locator('.annotation-span').count(), 0, 'the old demo\'s results stayed beside new text');
  assert.deepEqual(errors, []);
}

run({ lastDemoWins, slowDemoGivesWayToAnotherChoice, sampleTextDropsTheOldDemo, failedDemoDropsTheOldDemo });
