// Driven by backend/tests/test_reload_latest_browser.py.
const assert = require('node:assert/strict');
const { openApp, makeJob, makeTag, run } = require('./page_harness.cjs');

const TEXT = 'Tenant pays rent.';
const JOB_ID = '11111111-1111-4111-8111-111111111111';

// `server` is the job as the server holds it. A test changes it, as another tab would.
async function openJob(browser) {
  const server = makeJob(JOB_ID, TEXT, { annotations: [makeTag(TEXT, 'Tenant', 'party', ['Lessee']), makeTag(TEXT, 'rent', 'rent', ['Rent'])] });
  const state = { server, wait: null, down: false };
  const app = await openApp(browser, async ({ path, method }) => {
    if (path === `/enrich/${JOB_ID}`) {
      const answer = structuredClone(server);
      if (state.wait) await state.wait;
      return state.down ? 'abort' : { json: answer };
    }
    if (path === '/feedback' && method === 'POST') return { status: 201, json: {} };
    return undefined;
  }, { query: `?job=${JOB_ID}` });
  const { page } = app;
  await page.locator('.annotation-span').first().waitFor();
  await page.waitForFunction(() => !location.search.includes('job='));
  const reload = async () => { await page.reload(); await page.locator('.annotation-span').first().waitFor(); };
  const note = async () => {
    await page.locator('.annotation-span').first().click();
    return page.locator('#tooltipNoteInput').inputValue();
  };
  return { ...app, state, reload, note };
}

async function reloadShowsAnotherTabsWork(browser) {
  const { page, errors, settled, state, reload, note } = await openJob(browser);
  state.server.result.annotations[0].feedback = [{ rating: 'down', comment: 'Wrong party' }];
  state.server.result.annotations[1].state = 'rejected';
  await reload();
  await settled();
  assert.equal(await note(), 'Wrong party');
  assert.equal(await page.evaluate(() => accumulatedAnnotations[1].state), 'rejected');
  // The new copy also serves the next reload, with the server away.
  state.down = true;
  await reload();
  assert.equal(await note(), 'Wrong party');
  assert.deepEqual(errors, []);
}

async function newerWorkHereStays(browser) {
  const { page, errors, settled, state, reload, note } = await openJob(browser);
  state.server.result.annotations[0].feedback = [{ rating: 'down', comment: 'Older' }];
  let answer;
  state.wait = new Promise(resolve => { answer = resolve; });
  await reload();
  await note();
  await page.locator('#tooltip [data-rating="up"]').click();
  await page.waitForFunction(() => accumulatedAnnotations[0].feedback?.[0]?.rating === 'up');
  answer();
  await settled();
  assert.equal(await page.evaluate(() => _feedbackCache.party), 'up');
  assert.ok(await page.locator('#tooltip.visible').count(), 'the open popover closed');
  assert.deepEqual(errors, []);
}

async function unchangedJobIsNotRedrawn(browser) {
  const { page, errors, settled, state, reload } = await openJob(browser);
  let answer;
  state.wait = new Promise(resolve => { answer = resolve; });
  await reload();
  await page.locator('.annotation-span').first().click();
  answer();
  await settled();
  assert.ok(await page.locator('#tooltip.visible').count(), 'the open popover closed');
  assert.deepEqual(errors, []);
}

run({ reloadShowsAnotherTabsWork, newerWorkHereStays, unchangedJobIsNotRedrawn });
