// Driven by backend/tests/test_connection_errors_browser.py.
const assert = require('node:assert/strict');
const { openApp, makeJob, makeTag, run } = require('./page_harness.cjs');

const JOB = '66666666-6666-4666-8666-666666666666';
const TEXT = 'The tenant pays the rent.';
const POST_JOB = {
  job_id: JOB, job_status: 'completed', legacy: false, push_in_flight: false, insights_configured: false, push_allowed: true,
  post_job: { review: 'skipped', push: 'not_requested', review_status: 'not_required', push_status: 'not_requested', push_attempts: 0, revision: 1 },
};
const LOST = 'he server could not be reached. Check your connection, then try again.';

// `net.answer` replaces every API answer once the page is open: 'abort' is a lost connection.
async function open(browser) {
  const net = { answer: null };
  const job = makeJob(JOB, TEXT, { annotations: [makeTag(TEXT, 'tenant', 'a1', ['Tenant'])] });
  const app = await openApp(browser, ({ path }) => net.answer || (path === `/enrich/${JOB}` ? { json: job } : path === `/enrich/${JOB}/post-job` ? { json: POST_JOB } : undefined), { query: `?job=${JOB}` });
  await app.page.locator('#annotatedText .annotation-span').waitFor();
  await app.settled();
  return { ...app, net };
}

async function lostConnectionIsNamed(browser) {
  const { page, net, settled } = await open(browser);
  const alerts = [];
  page.on('dialog', dialog => { alerts.push(dialog.message()); void dialog.accept(); });
  net.answer = 'abort';
  const text = async (selector, act) => {
    await page.evaluate(act);
    await settled();
    return (await page.locator(selector).textContent()).trim();
  };
  assert.equal(await text('#infoToast', () => togglePropositionMode(true)), `T${LOST}`);
  assert.match(await text('#postJobPanel', () => document.getElementById('postJobReviewToggle').click()), new RegExp(`Could not update this job: t${LOST}`));
  assert.equal(await text('#folioModalError', () => _refreshFolioModal()), `Could not load the status: t${LOST}`);
  assert.equal(await text('#folioModalError', () => checkFolioUpdateFromModal()), `Check failed: t${LOST}`);
  assert.equal(await text('#graphModalTitle', () => openGraphModal('https://example.org/Tenant')), `T${LOST}`);
  await page.keyboard.press('Escape');
  await page.evaluate(() => {
    openSynthetic();
    selectedDocType = 'lease';
    void generateSynthetic();
  });
  await settled();
  assert.deepEqual(alerts, [`Generation failed: t${LOST}`]);
  assert.doesNotMatch(await page.locator('body').innerText(), /Failed to fetch/);
}

// A proxy that answers with its own error page is not a lost connection, and its HTML is no message.
async function errorPageIsNamed(browser) {
  const { page, net, settled } = await open(browser);
  net.answer = { status: 200, body: '<html>Bad gateway</html>', contentType: 'text/html' };
  await page.evaluate(() => togglePropositionMode(true));
  await settled();
  assert.equal(await page.locator('#infoToast').textContent(), 'The server sent an unreadable answer. Try again in a minute.');
}

async function insightsCanBeTriedAgain(browser) {
  const { page, net, settled } = await open(browser);
  net.answer = 'abort';
  await page.locator('#tabbtn-insights').click();
  const again = page.getByRole('button', { name: 'Try again' });
  await again.waitFor();
  assert.match(await page.locator('#insightsPanel').innerText(), /^Could not load insights\./);
  net.answer = { json: { total_feedback: 0, thumbs_up: 0, thumbs_down: 0, recent_feedback: [] } };
  await again.click();
  await page.locator('#insightsPanel').getByText('No feedback yet.').waitFor();
  await settled();
  assert.equal(await page.evaluate(() => document.activeElement.closest('#insightsPanel') !== null), true, 'focus is lost');
}

run({ lostConnectionIsNamed, errorPageIsNamed, insightsCanBeTriedAgain });
