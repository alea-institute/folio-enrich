// Driven by backend/tests/test_run_state_browser.py.
const assert = require('node:assert/strict');
const { openApp, makeJob, makeTag, run } = require('./page_harness.cjs');

const FIRST = 'Smith claimed damages in the court.';
const SECOND = 'The tenant signed the lease agreement on Monday morning.';
const IDS = ['11111111-1111-4111-8111-111111111111', '22222222-2222-4222-8222-222222222222'];

function finishedJob(index, text = [FIRST, SECOND][index]) {
  const [word, label] = index ? ['lease', 'Lease'] : ['damages', 'Damages'];
  const spanOf = value => ({ start: text.indexOf(value), end: text.indexOf(value) + value.length, text: value });
  return makeJob(IDS[index], text, {
    annotations: [makeTag(text, word, `tag-${index}`, [label])],
    individuals: index ? [] : [{ id: 'smith', name: 'Smith', mention_text: 'Smith', individual_type: 'named_entity', span: spanOf('Smith'), class_links: [], confidence: 0.9 }],
    properties: index ? [] : [{ id: 'claimed', property_text: 'claimed', folio_label: 'Claimed', folio_iri: 'https://example.org/claimed', span: spanOf('claimed'), confidence: 0.9 }],
    metadata: { activity_log: [{ stage: 'ingestion', msg: `log ${index}` }], document_type: index ? '' : 'Complaint' },
  });
}

const sse = events => ({
  contentType: 'text/event-stream',
  body: events.map(([event, data]) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`).join(''),
});
const completed = job => sse([
  ['activity', job.result.metadata.activity_log[0]],
  ['complete', { status: 'completed', total_annotations: job.result.annotations.length }],
]);

// Runs finish at once unless `stream` holds them.
function server(overrides = {}) {
  const jobs = [finishedJob(0), finishedJob(1)];
  let submitted = 0;
  const api = async call => {
    const { method, path } = call;
    const index = IDS.findIndex(id => path.startsWith(`/enrich/${id}`));
    const override = await overrides.api?.(call, index, jobs);
    if (override) return override;
    if (method === 'POST' && path === '/enrich') return { status: 202, json: { job_id: IDS[submitted++], status: 'pending', post_job: null } };
    if (path.endsWith('/stream')) return completed(jobs[index]);
    if (method === 'GET' && path === `/enrich/${IDS[index]}`) return { json: jobs[index] };
  };
  return { api, jobs };
}

const status = (page, text) => page.locator('#statusText').filter({ hasText: text }).waitFor();
const annotated = page => page.locator('#annotatedText');

async function submit(page, text) {
  await page.evaluate(() => { _llmBannerDismissed = true; });
  await page.locator('#docInput').fill(text);
  await page.locator('#enrichBtn').click();
}

async function secondRunStartsClean(browser) {
  const stub = server({ api: ({ path }, index) => index === 1 && path.endsWith('/stream') ? 'handled' : undefined });
  const { page, errors } = await openApp(browser, stub.api);
  await submit(page, FIRST);
  await annotated(page).getByText('Smith').waitFor();
  await page.locator('#activityLog').getByText('log 0').waitFor({ state: 'attached' });
  await submit(page, SECOND);
  await status(page, 'submitted');
  assert.equal(await annotated(page).textContent(), '');
  assert.equal(await page.locator('#activityLog').textContent(), '');
  assert.doesNotMatch(await page.locator('#tab-individuals').textContent(), /Smith/);
  assert.doesNotMatch(await page.locator('#tab-properties').textContent(), /claimed/i);
  assert.equal(await page.locator('#docTypeBanner').isVisible(), false);
  await page.evaluate(([text, tag]) => { normalizedText = text; addAnnotationToView(tag); }, [SECOND, stub.jobs[1].result.annotations[0]]);
  await annotated(page).getByText('lease', { exact: true }).waitFor();
  assert.equal(await page.locator('#annotatedText .individual-span, #annotatedText .property-span').count(), 0);
  assert.deepEqual(errors, []);
}

async function resumed(browser, storage) {
  let held = true;
  const stub = server({ api: ({ path }, index) => index === 0 && held && path.endsWith('/stream') ? 'handled' : undefined });
  const { page } = await openApp(browser, stub.api);
  if (storage) await page.evaluate(storage);
  await submit(page, FIRST);
  await status(page, 'submitted');
  await page.reload();
  await status(page, 'Reconnecting to your job…');
  assert.equal(await page.locator('#enrichBtn').isDisabled(), true);
  await page.waitForFunction(text => document.getElementById('docInput').value === text, FIRST);
  held = false;
  await page.reload();
  await annotated(page).getByText('Smith').waitFor();
  await status(page, 'Completed');
  assert.equal(await page.locator('#enrichBtn').isDisabled(), false);
  await page.reload();
  await status(page, 'Completed: 1 annotations');
  await annotated(page).getByText('Smith').waitFor();
}

const reloadDuringRunResumes = browser => resumed(browser);

const reloadResumesWithoutStoredText = browser => resumed(browser, () => {
  sessionStorage.setItem('filler', 'x'.repeat(5 * 1024 * 1024 - 400));
});

async function clearDuringRun(browser) {
  const stub = server({ api: ({ path }, index) => index === 0 && path.endsWith('/stream') ? 'handled' : undefined });
  const { page } = await openApp(browser, stub.api);
  await submit(page, FIRST);
  await status(page, 'submitted');
  await page.getByRole('button', { name: 'Clear', exact: true }).click();
  assert.equal(await page.locator('#enrichBtn').isDisabled(), false);
  assert.equal(await page.locator('#enrichBtn').textContent(), 'Enrich Document');
  await page.reload();
  await status(page, 'Ready');
  await submit(page, SECOND);
  await annotated(page).getByText('lease', { exact: true }).waitFor();
}

async function demoDuringRun(browser) {
  let stream;
  const stub = server({ api: ({ path, route }, index) => {
    if (index !== 0 || !path.endsWith('/stream')) return undefined;
    stream = route;
    return 'handled';
  } });
  const { page } = await openApp(browser, stub.api);
  await submit(page, FIRST);
  await status(page, 'submitted');
  await page.evaluate(() => loadDemoExemplar('motion'));
  await status(page, 'Demo:');
  assert.equal(await page.evaluate(() => jobInFlight()), false);
  assert.equal(await page.locator('#enrichBtn').isDisabled(), false);
  await stream.fulfill({ status: 200, ...completed(stub.jobs[0]) }).catch(() => {});
  await page.waitForTimeout(200);
  await status(page, 'Demo:');
}

async function clearEmptiesEveryTab(browser) {
  const { page } = await openApp(browser, server().api);
  await submit(page, FIRST);
  await annotated(page).getByText('Smith').waitFor();
  await page.getByRole('button', { name: 'Clear', exact: true }).click();
  for (const tab of ['annotated', 'concepts', 'triples', 'metadata', 'individuals', 'properties', 'propositions']) {
    assert.doesNotMatch(await page.locator(`#tab-${tab}`).textContent(), /Smith|claimed|Damages/i, tab);
  }
}

async function resultsLoadAfterServerError(browser) {
  let failures = 2;
  const stub = server({ api: ({ method, path }) => method === 'GET' && path === `/enrich/${IDS[0]}` && failures-- > 0 ? { status: 500, json: {} } : undefined });
  const { page } = await openApp(browser, stub.api);
  await submit(page, FIRST);
  await page.waitForFunction(id => currentJob?.id === id, IDS[0]);
  await status(page, 'Completed');
  assert.match(await page.locator('#tab-individuals').textContent(), /Smith/);
  assert.match(await page.locator('#exportButtons').textContent(), /JSON/);
}

// A finished job's body can arrive after the user clears the page.
async function lateResultsLeaveNewWorkAlone(browser) {
  const { page } = await openApp(browser, server().api);
  await submit(page, FIRST);
  await annotated(page).getByText('Smith').waitFor();
  await page.evaluate(async () => {
    const realFetch = window.fetch;
    let release;
    window.fetch = async (...args) => {
      const response = await realFetch(...args);
      const body = await response.json();
      response.json = async () => { await new Promise(resolve => { release = resolve; }); return body; };
      return response;
    };
    const late = fetchFinalJob();
    while (!release) await new Promise(resolve => setTimeout(resolve, 10));
    window.fetch = realFetch;
    clearAll();
    release();
    await late;
  });
  assert.equal(await annotated(page).textContent(), '');
  assert.equal(await page.evaluate(() => currentJob), null);
}

// The stream drops, so the page polls. An early answer must not arrive after a later one.
async function slowAnswersStayInOrder(browser) {
  let calls = 0;
  const stub = server({ api: async ({ method, path }, index, jobs) => {
    if (path.endsWith('/stream')) return 'abort';
    if (method !== 'GET' || path !== `/enrich/${IDS[0]}`) return undefined;
    calls += 1;
    if (calls > 1) return undefined;
    await new Promise(resolve => setTimeout(resolve, 1500));
    return { json: { ...jobs[0], status: 'matching', result: {} } };
  } });
  const { page } = await openApp(browser, stub.api);
  await submit(page, FIRST);
  await status(page, 'Completed');
  await page.waitForTimeout(1800);
  assert.match(await page.locator('#statusText').textContent(), /^Completed/);
  await annotated(page).getByText('Smith').waitFor();
}

// The stream carries the log. When it drops, the finished job still has every entry.
async function logIsWholeAfterADrop(browser) {
  const stub = server({ api: ({ path }, _index, jobs) => {
    // The body ends without a `complete` event, as when the connection drops.
    if (path.endsWith('/stream')) return sse([['activity', jobs[0].result.metadata.activity_log[0]]]);
  } });
  const log = stub.jobs[0].result.metadata.activity_log;
  log.push({ stage: 'llm_concept', msg: 'found two' }, { stage: 'resolution', msg: 'resolved two' });
  const { page } = await openApp(browser, stub.api);
  await submit(page, FIRST);
  await status(page, 'Completed');
  const shown = () => page.locator('#activityLog .activity-msg').allTextContents();
  assert.deepEqual(await shown(), ['log 0', 'found two', 'resolved two']);
  await page.reload();
  await annotated(page).getByText('Smith').waitFor();
  assert.deepEqual(await shown(), ['log 0', 'found two', 'resolved two']);
}

async function failedRunShowsItsWholeLog(browser) {
  const stub = server({ api: ({ path }, _index, jobs) => {
    if (path.endsWith('/stream')) return sse([['activity', jobs[0].result.metadata.activity_log[0]]]);
  } });
  Object.assign(stub.jobs[0], { status: 'failed', error: 'no text found' });
  stub.jobs[0].result.metadata.activity_log.push({ stage: 'orchestrator', msg: 'stopped' });
  const { page } = await openApp(browser, stub.api);
  await submit(page, FIRST);
  await status(page, 'Failed: no text found');
  assert.deepEqual(await page.locator('#activityLog .activity-msg').allTextContents(), ['log 0', 'stopped']);
}

async function missingJobEndsRun(browser) {
  const stub = server({ api: ({ method, path }, index) => {
    if (path.endsWith('/stream')) return 'abort';
    return method === 'GET' && index === 0 ? { status: 404, json: { detail: 'Job not found' } } : undefined;
  } });
  const { page } = await openApp(browser, stub.api);
  await submit(page, FIRST);
  await status(page, 'This job is no longer on the server. Enrich the document again.');
  assert.equal(await page.locator('#enrichBtn').isDisabled(), false);
  assert.equal(await page.locator('#docInput').inputValue(), FIRST);
  await page.reload();
  await status(page, 'Ready');
}

async function lostConnectionSaysSo(browser) {
  let online = false;
  const stub = server({ api: ({ path }, index) => {
    if (path.endsWith('/stream')) return 'abort';
    return index === 0 && !online ? 'abort' : undefined;
  } });
  const { page } = await openApp(browser, stub.api);
  await submit(page, FIRST);
  await status(page, 'Connection lost. Trying again…');
  await page.evaluate(() => { const now = Date.now; Date.now = () => now() + 6 * 60 * 1000; });
  await status(page, 'Connection lost. Reload the page to check this job.');
  assert.equal(await page.locator('#enrichBtn').isDisabled(), false);
  online = true;
  await page.reload();
  await annotated(page).getByText('Smith').waitFor();
}

// The browser cannot store a very long result. A reload must not show the previous one.
async function longResultsSurviveReload(browser) {
  const stub = server();
  const { page } = await openApp(browser, stub.api);
  await submit(page, FIRST);
  await annotated(page).getByText('Smith').waitFor();
  await page.reload();
  await status(page, '(cached)');
  const long = SECOND + ' Rent is due.'.repeat(500000);
  stub.jobs[1] = finishedJob(1, long);
  await page.evaluate(() => { _llmBannerDismissed = true; });
  await page.evaluate(text => { document.getElementById('docInput').value = text; submitEnrichment(); }, SECOND);
  await annotated(page).getByText('lease', { exact: true }).waitFor();
  await page.waitForFunction(() => currentJob?.id === currentJobId);
  await page.reload();
  await annotated(page).getByText('lease', { exact: true }).waitFor();
  assert.doesNotMatch(await annotated(page).textContent(), /Smith/);
}

// A run replaces the document on screen. Back and Forward must reach each reviewed document again.
async function backReturnsToTheLastDocument(browser) {
  const stub = server();
  const { page, errors, settled } = await openApp(browser, stub.api);
  const shows = async (index) => {
    await annotated(page).getByText(['Smith', 'lease'][index], { exact: true }).waitFor();
    await settled();
    assert.equal(await page.evaluate(() => currentJobId), IDS[index]);
    assert.equal(await page.locator('#docInput').inputValue(), [FIRST, SECOND][index]);
  };
  await submit(page, FIRST);
  await shows(0);
  stub.jobs[0].result.annotations[0].state = 'rejected';  // the reviewer removed a tag
  await submit(page, SECOND);
  await shows(1);
  await page.goBack();
  await shows(0);
  assert.equal(await page.evaluate(() => currentJob.result.annotations[0].state), 'rejected');
  await page.goForward();
  await shows(1);
  // Two quick steps end on the entry the browser ends on.
  await page.evaluate(() => {
    window.addEventListener('popstate', () => history.forward(), { once: true });
    history.back();
  });
  await page.waitForTimeout(300);
  await shows(1);
  await page.goBack();
  await shows(0);
  await page.reload();
  await shows(0);
  assert.deepEqual(errors, []);
}

async function backUndoesClear(browser) {
  const { page, settled } = await openApp(browser, server().api);
  await submit(page, FIRST);
  await annotated(page).getByText('Smith').waitFor();
  await page.getByRole('button', { name: 'Clear', exact: true }).click();
  assert.equal(await annotated(page).textContent(), '');
  await page.goBack();
  await annotated(page).getByText('Smith').waitFor();
  await settled();
  await page.goForward();
  await status(page, 'Ready');
  assert.equal(await annotated(page).textContent(), '');
  assert.equal(await page.locator('#docInput').inputValue(), '');
}

async function backReturnsFromADemo(browser) {
  const { page } = await openApp(browser, server().api);
  await submit(page, FIRST);
  await annotated(page).getByText('Smith').waitFor();
  await page.evaluate(() => loadDemoExemplar('motion'));
  await status(page, 'Demo:');
  await page.goBack();
  await annotated(page).getByText('Smith').waitFor();
  await status(page, 'Completed: 1 annotations');
  assert.equal(await page.evaluate(() => isDemoMode), false);
}

async function forwardFollowsTheRunAgain(browser) {
  let streams = 0;
  const stub = server({ api: ({ path }, index, jobs) => {
    if (index !== 1 || !path.endsWith('/stream')) return undefined;
    if (!streams++) return 'handled';
    jobs[1].status = 'completed';
    return undefined;
  } });
  stub.jobs[1].status = 'enriching';
  const { page, errors } = await openApp(browser, stub.api);
  await submit(page, FIRST);
  await annotated(page).getByText('Smith').waitFor();
  await submit(page, SECOND);
  await status(page, 'submitted');
  await page.goBack();
  await annotated(page).getByText('Smith').waitFor();
  assert.equal(await page.locator('#enrichBtn').isDisabled(), false);
  await page.goForward();
  await status(page, 'Completed');
  await annotated(page).getByText('lease', { exact: true }).waitFor();
  assert.deepEqual(errors, []);
}

// The box holds the run's text again, so the warning about its unread pages must stand beside it.
async function forwardKeepsTheUnreadNotice(browser) {
  const notice = 'Page 2 of 3 gave no text.';
  const stub = server({ api: ({ path }, index) => index === 1 && path.endsWith('/stream') ? 'handled' : undefined });
  Object.assign(stub.jobs[1], { status: 'enriching' }).input.notices = [notice];
  const { page } = await openApp(browser, stub.api);
  await submit(page, FIRST);
  await annotated(page).getByText('Smith').waitFor();
  await submit(page, SECOND);
  await status(page, 'submitted');
  await page.goBack();
  await annotated(page).getByText('Smith').waitFor();
  assert.equal(await page.locator('#unreadNotice').textContent(), '');
  await page.goForward();
  await status(page, 'Reconnecting');
  assert.equal(await page.locator('#docInput').inputValue(), SECOND);
  assert.equal(await page.locator('#unreadNotice').textContent(), notice);
}

// A failed run keeps its text and its reason. The document before it must not stand in its place.
async function forwardReachesAFailedRun(browser) {
  const stub = server({ api: ({ path }, index) => index === 1 && path.endsWith('/stream')
    ? sse([['complete', { status: 'failed', error: 'The model gave no answer' }]]) : undefined });
  Object.assign(stub.jobs[1], { status: 'failed', error: 'The model gave no answer' });
  const { page, errors } = await openApp(browser, stub.api);
  await submit(page, FIRST);
  await annotated(page).getByText('Smith').waitFor();
  await submit(page, SECOND);
  await status(page, 'The model gave no answer');
  await page.goBack();
  await annotated(page).getByText('Smith').waitFor();
  await page.goForward();
  await status(page, 'The model gave no answer');
  assert.equal(await page.locator('#docInput').inputValue(), SECOND);
  assert.equal(await annotated(page).textContent(), '');
  assert.equal(await page.locator('#enrichBtn').isDisabled(), false);
  assert.equal(await page.evaluate(() => sessionStorage.getItem('folio_enrich_running')), null);
  assert.deepEqual(errors, []);
}

run({
  backReturnsToTheLastDocument, backUndoesClear, backReturnsFromADemo, forwardFollowsTheRunAgain, forwardKeepsTheUnreadNotice, forwardReachesAFailedRun,
  secondRunStartsClean, reloadDuringRunResumes, reloadResumesWithoutStoredText, clearDuringRun,
  demoDuringRun, clearEmptiesEveryTab, resultsLoadAfterServerError, lateResultsLeaveNewWorkAlone,
  logIsWholeAfterADrop, failedRunShowsItsWholeLog,
  slowAnswersStayInOrder, missingJobEndsRun, lostConnectionSaysSo, longResultsSurviveReload,
});
