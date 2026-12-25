// Starting a run from the keyboard keeps the reader's place. Driven by backend/tests/test_run_focus_browser.py.
const assert = require('node:assert/strict');
const { openApp, makeJob, run } = require('./page_harness.cjs');

const ID = '00000000-0000-4000-8000-000000000001';
const TEXT = 'Tenant pays rent.';

async function startRun(browser, reply) {
  let finish;
  const gate = new Promise(resolve => { finish = resolve; });
  const app = await openApp(browser, async ({ method, path }) => {
    if (method === 'POST' && path === '/enrich') { await gate; return reply; }
    if (path === `/enrich/${ID}/stream`) {
      return { contentType: 'text/event-stream', body: 'event: complete\ndata: {"status":"completed","total_annotations":0}\n\n' };
    }
    if (path === `/enrich/${ID}`) return { json: makeJob(ID, TEXT) };
    return undefined;
  });
  await app.page.evaluate(() => { _llmBannerDismissed = true; });
  await app.page.locator('#docInput').fill(TEXT);
  await app.page.locator('#enrichBtn').focus();
  await app.page.keyboard.press('Enter');
  await app.page.waitForFunction(() => document.getElementById('enrichBtn').disabled);
  const ended = () => app.page.waitForFunction(() => !document.getElementById('enrichBtn').disabled);
  return { ...app, finish, ended, focus: () => app.page.evaluate(() => document.activeElement.id || document.activeElement.tagName) };
}

const ACCEPTED = { status: 202, json: { job_id: ID, status: 'pending', post_job: null } };

async function finishedRunReturnsFocus(browser) {
  const { finish, ended, focus, settled, errors } = await startRun(browser, ACCEPTED);
  finish();
  await ended();
  await settled();
  assert.equal(await focus(), 'enrichBtn');
  assert.deepEqual(errors, []);
}

async function refusedRunReturnsFocus(browser) {
  const { finish, ended, focus } = await startRun(browser, { status: 422, json: { detail: 'Text is too long' } });
  finish();
  await ended();
  assert.equal(await focus(), 'enrichBtn');
}

async function readerWhoMovedOnIsLeftAlone(browser) {
  const { page, finish, ended, focus } = await startRun(browser, ACCEPTED);
  await page.locator('#docInput').focus();
  finish();
  await ended();
  assert.equal(await focus(), 'docInput');
}

run({ finishedRunReturnsFocus, refusedRunReturnsFocus, readerWhoMovedOnIsLeftAlone });
