// Driven by backend/tests/test_ollama_setup_browser.py.
const assert = require('node:assert/strict');
const { openApp, run } = require('./page_harness.cjs');

const RUNNING = { status: 'running', version: '1', models: ['a'], missing_models: ['b', 'c'] };
// The server frames each message with CRLF.
const stream = events => ({
  contentType: 'text/event-stream',
  body: events.map(([event, data]) => `event: ${event}\r\ndata: ${JSON.stringify(data)}\r\n\r\n`).join(''),
});

async function runWizard(browser, status, answers) {
  const app = await openApp(browser, ({ path }) => {
    if (path === '/ollama/status') return { json: status };
    if (path === '/ollama/pull' || path === '/ollama/setup') return answers.shift();
    return undefined;
  });
  const { page, settled } = app;
  await page.evaluate(() => openOllamaWizard());
  await page.locator('#wizardStartBtn').click();
  await settled();
  return { ...app, step: async n => [await page.locator(`#wizStep${n}`).getAttribute('class'), await page.locator(`#wizDetail${n}`).innerText()] };
}

const lost = [['pull_start', { model: 'b' }], ['pull_error', { model: 'b', error: 'disk full' }], ['pull_start', { model: 'c' }], ['complete', {}]];

async function failedDownloadIsNotReady(browser) {
  const { page, errors, step, settled } = await runWizard(browser, RUNNING, [stream(lost), stream([['complete', {}]])]);
  assert.deepEqual(await step(3), ['wizard-step error', 'Not downloaded: b (disk full)']);
  await page.locator('#wizardStartBtn').filter({ hasText: 'Try again' }).click();
  await settled();
  assert.deepEqual(await step(3), ['wizard-step done', 'All models ready']);
  assert.equal(await page.locator('#wizardStartBtn').innerText(), 'Done');
  assert.deepEqual(errors, []);
}

async function failedSetupDownloadIsNotReady(browser) {
  const { errors, step } = await runWizard(browser, { status: 'installed' }, [stream([['status', { step: 'pull', message: 'Downloading' }], ...lost])]);
  assert.deepEqual(await step(3), ['wizard-step error', 'Not downloaded: b (disk full)']);
  assert.deepEqual(errors, []);
}

async function lostConnectionStopsTheSpinner(browser) {
  const { page, errors, step } = await runWizard(browser, { status: 'not_installed' }, ['abort']);
  assert.deepEqual(await step(1), ['wizard-step error', 'Connection lost. Try again.']);
  assert.equal(await page.locator('.wizard-step.active').count(), 0);
  assert.equal(await page.locator('#wizardStartBtn').innerText(), 'Try again');
  assert.deepEqual(errors, []);
}

async function cutDownloadIsNotReady(browser) {
  const { errors, step } = await runWizard(browser, RUNNING, [stream([['pull_start', { model: 'b' }], ['pull_progress', { model: 'b', status: 'pulling', percent: 40 }]])]);
  assert.deepEqual(await step(3), ['wizard-step error', 'Connection lost. Try again.']);
  assert.deepEqual(errors, []);
}

async function setupStillFinishes(browser) {
  const { page, errors, step } = await runWizard(browser, { status: 'not_installed' }, [stream([
    ['status', { step: 'detect', message: 'Checking' }], ['status', { step: 'install', message: 'Installing' }], ['install', { message: 'x' }],
    ['status', { step: 'start', message: 'Starting' }], ['status', { step: 'pull', message: 'Downloading' }], ['pull_start', { model: 'b' }], ['complete', {}]])]);
  assert.deepEqual([await step(1), await step(2), await step(3)],
    [['wizard-step done', 'Installed'], ['wizard-step done', 'Server running'], ['wizard-step done', 'All models ready']]);
  assert.equal(await page.locator('#wizardStartBtn').isDisabled(), true);
  assert.deepEqual(errors, []);
}

run({
  failedDownloadIsNotReady, failedSetupDownloadIsNotReady, lostConnectionStopsTheSpinner,
  cutDownloadIsNotReady, setupStillFinishes,
});
