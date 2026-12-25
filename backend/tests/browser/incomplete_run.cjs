// Driven by backend/tests/test_incomplete_run_browser.py.
const assert = require('node:assert/strict');
const { openApp, makeJob, makeTag, run } = require('./page_harness.cjs');

const TEXT = 'Smith claimed damages in the court.';
const ID = '11111111-1111-4111-8111-111111111111';
const LOG = [{ ts: '2026-01-02T03:04:05Z', stage: 'llm_concept', msg: 'Incomplete: 3 of 4 text chunks failed (TimeoutError)' }];

async function finish(browser, metadata, options) {
  const job = makeJob(ID, TEXT, { annotations: [makeTag(TEXT, 'damages', 'tag', ['Damages'])], metadata: { activity_log: LOG, ...metadata } });
  const events = [...LOG.map(entry => ['activity', entry]), ['complete', { status: 'completed', total_annotations: 1 }]];
  const app = await openApp(browser, async ({ method, path }) => {
    if (method === 'POST' && path === '/enrich') return { status: 202, json: { job_id: ID, status: 'pending', post_job: null } };
    if (path.endsWith('/stream')) return {
      contentType: 'text/event-stream',
      body: events.map(([event, data]) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`).join(''),
    };
    if (path === `/enrich/${ID}`) return { json: job };
  }, options);
  await app.page.evaluate(() => { _llmBannerDismissed = true; });
  await app.page.evaluate(text => { document.getElementById('docInput').value = text; submitEnrichment(); }, TEXT);
  await app.page.locator('#annotatedText').getByText('damages').waitFor();
  await app.settled();
  return app;
}

const LOST = { stage_failures: [{ stage: 'llm_concept', msg: '3 of 4 text chunks failed', error: 'TimeoutError' }] };

async function lostWorkIsSaid(browser) {
  const { page, errors, settled } = await finish(browser, LOST);
  const notice = page.locator('#incompleteNotice');
  await notice.getByText('Some steps failed, so these results may be incomplete.').waitFor();
  await notice.getByRole('button', { name: 'Show log' }).click();
  await page.locator('#activityLog').getByText('3 of 4 text chunks failed').waitFor();
  await page.reload();
  await notice.waitFor();
  await page.getByRole('button', { name: 'Clear', exact: true }).click();
  await settled();
  assert.equal(await notice.isVisible(), false);
  assert.deepEqual(errors, []);
}

async function completeRunStaysQuiet(browser) {
  const { page, errors } = await finish(browser, {});
  assert.equal(await page.locator('#incompleteNotice').isVisible(), false);
  assert.deepEqual(errors, []);
}

run({ lostWorkIsSaid, completeRunStaysQuiet });
