// Driven by backend/tests/test_saved_edits_browser.py.
const assert = require('node:assert/strict');
const { ORIGIN, openApp, makeJob, makeTag, run } = require('./page_harness.cjs');

const TEXT = 'The court dismissed the claim and the negligence count.';
const JOB = '11111111-1111-4111-8111-111111111111';

// A small stand-in for the enrich routes that keeps what it is told, like the real store.
function server({ fail = () => false } = {}) {
  const job = makeJob(JOB, TEXT, { annotations: [
    makeTag(TEXT, 'court', 'court', ['Court']),
    makeTag(TEXT, 'claim', 'claim', ['Claim', 'Cause of Action']),
    makeTag(TEXT, 'negligence', 'negligence', ['Negligence']),
  ] });
  const tag = id => job.result.annotations.find(item => item.id === id);
  const api = ({ method, path, body }) => {
    if (method === 'POST' && fail(path)) return fail(path) === 'abort' ? 'abort' : { status: 500, json: {} };
    if (method === 'GET' && path === `/enrich/${JOB}`) return { json: job };
    if (method === 'POST' && path === '/feedback') {
      const item = { id: 'fb', rating: body.rating, comment: body.comment };
      tag(body.annotation_id).feedback = [item];
      return { status: 201, json: { id: 'fb' } };
    }
    const [, id, action] = path.match(/\/annotations\/([^/]+)\/(\w+)$/) || [];
    if (action === 'reject') { Object.assign(tag(id), { state: 'rejected', feedback: [{ rating: 'dismissed', comment: '' }] }); return { json: { folio_iri: null, same_concept_count: 0 } }; }
    if (action === 'restore') { Object.assign(tag(id), { state: 'confirmed', feedback: [] }); return { json: { status: 'restored' } }; }
    if (action === 'promote') {
      const { concepts } = tag(id);
      concepts.unshift(...concepts.splice(body.concept_index, 1));
      return { json: { promoted_iri: concepts[0].folio_iri } };
    }
  };
  return { api, job };
}

const span = (page, id) => page.locator(`#annotatedText .annotation-span[data-ann-id="${id}"]`);

async function openJob(browser, options) {
  const stub = server(options);
  const app = await openApp(browser, stub.api, { query: `?job=${JOB}` });
  await span(app.page, 'court').waitFor();
  await app.page.waitForFunction(() => !location.search.includes('job='));
  return { ...app, ...stub };
}

async function removeTag(page, id) {
  await span(page, id).click();
  await page.locator('#tooltip [data-remove-tag]').click();
  await page.locator('#tooltip').getByRole('button', { name: 'Remove', exact: true }).click();
}

const notice = (page, text) => page.locator('.undo-toast').filter({ hasText: text }).waitFor();

async function removedTagSurvivesReload(browser) {
  const { page, errors, settled } = await openJob(browser);
  await removeTag(page, 'court');
  await page.locator('[data-ann-id="court"][data-state="rejected"]').waitFor();
  await notice(page, 'Tag removed');
  await page.reload();
  await span(page, 'court').waitFor();
  assert.equal(await span(page, 'court').getAttribute('data-state'), 'rejected');

  await span(page, 'court').click();
  await page.locator('#tooltip [data-restore-tag]').click();
  await page.locator('[data-ann-id="court"][data-state="confirmed"]').waitFor();
  await settled();
  await page.reload();
  await span(page, 'court').waitFor();
  assert.equal(await span(page, 'court').getAttribute('data-state'), 'confirmed');
  assert.deepEqual(errors, []);
}

async function swapSurvivesNextEditAndReload(browser) {
  const { page, errors } = await openJob(browser);
  await page.evaluate(() => promoteConcept('claim', 1));
  await page.locator('[data-ann-id="claim"][data-label="Cause of Action"]').waitFor();
  await removeTag(page, 'negligence');
  await page.locator('[data-ann-id="negligence"][data-state="rejected"]').waitFor();
  assert.equal(await span(page, 'claim').getAttribute('data-label'), 'Cause of Action');
  await notice(page, 'Tag removed');
  await page.reload();
  await span(page, 'claim').waitFor();
  assert.equal(await span(page, 'claim').getAttribute('data-label'), 'Cause of Action');
  assert.equal(await span(page, 'negligence').getAttribute('data-state'), 'rejected');
  assert.deepEqual(errors, []);
}

async function ratingAndNoteSurviveReload(browser) {
  const { page, job, settled } = await openJob(browser);
  await span(page, 'court').click();
  await page.locator('#tooltip [data-rating="up"]').click();
  const note = page.locator('#tooltipNoteInput');
  await note.fill('Correct court');
  await note.blur();
  await settled();
  assert.equal(job.result.annotations[0].feedback[0].comment, 'Correct court');
  await page.reload();
  await span(page, 'court').click();
  await page.locator('#tooltip [data-rating="up"].active-up').waitFor();
  assert.equal(await page.locator('#tooltipNoteInput').inputValue(), 'Correct court');
}

async function failedEditsSaySo(browser) {
  let failure = 'abort';
  const { page } = await openJob(browser, { fail: () => failure });
  for (failure of ['abort', 'status']) {
    await removeTag(page, 'court');
    await notice(page, 'The tag was not removed. Try again.');
    assert.equal(await span(page, 'court').getAttribute('data-state'), 'confirmed');
    await page.evaluate(() => promoteConcept('claim', 1));
    await notice(page, 'The concept was not changed. Try again.');
    await page.evaluate(() => bulkDismiss('https://example.org/Court'));
    await notice(page, 'The tags were not removed. Try again.');
    await page.evaluate(() => cascadePromote('https://example.org/Claim', 'https://example.org/Court', ['claim'], currentJob));
    await notice(page, 'The related tags were not updated. Try again.');
    await span(page, 'court').click();
    await page.locator('#tooltip [data-rating="up"]').click();
    await notice(page, 'Your rating was not saved. Try again.');
    assert.equal(await page.locator('#tooltip .active-up').count(), 0);
    assert.equal(await page.locator('.undo-toast[role="alert"]').count(), 1);
    await page.keyboard.press('Escape');
  }
  failure = false;
  await removeTag(page, 'court');
  await notice(page, 'Tag removed');
  failure = 'status';
  await page.evaluate(() => restoreAnnotation('court'));
  await notice(page, 'The tag was not restored. Try again.');
  assert.equal(await span(page, 'court').getAttribute('data-state'), 'rejected');
}

async function failedNoteIsRetried(browser) {
  let failing = false;
  const { page, job, settled } = await openJob(browser, { fail: path => failing && path === '/feedback' });
  await span(page, 'court').click();
  await page.locator('#tooltip [data-rating="up"]').click();
  await settled();
  failing = true;
  const note = page.locator('#tooltipNoteInput');
  await note.fill('Keep this');
  await note.blur();
  await notice(page, 'Your note was not saved. Select the note and click away to try again.');
  assert.equal(await note.inputValue(), 'Keep this');
  failing = false;
  await note.focus();
  await note.blur();
  await settled();
  assert.equal(job.result.annotations[0].feedback[0].comment, 'Keep this');
}

async function unratedNoteAsksForRating(browser) {
  const { page, job, settled } = await openJob(browser);
  await span(page, 'court').click();
  const note = page.locator('#detailFeedbackNote');
  await page.evaluate(() => document.getElementById('mainLayout').classList.remove('detail-hidden'));
  await note.fill('No rating yet');
  await note.blur();
  await notice(page, 'Choose thumbs up or thumbs down to save this note.');
  await span(page, 'court').click();
  await page.locator('#tooltip [data-rating="down"]').click();
  await settled();
  assert.deepEqual(job.result.annotations[0].feedback[0], { id: 'fb', rating: 'down', comment: 'No rating yet' });
}

// A removal used to put its own words in the note box after a reload.
async function removedTagKeepsItsNoteAfterReload(browser) {
  const stub = server();
  const [court] = stub.job.result.annotations;
  const down = { id: 'fb', rating: 'down', comment: 'Wrong court' };
  Object.assign(court, { state: 'rejected', feedback: [{ ...down, rating: 'dismissed', removal_reason: 'Removed as false positive' }] });
  const posts = [];
  const { page, settled, errors } = await openApp(browser, call => {
    if (call.method === 'POST') posts.push(call.path);
    if (!call.path.endsWith('/restore')) return stub.api(call);
    Object.assign(court, { state: 'confirmed', feedback: [down] });
    return { json: { status: 'restored', feedback: [down] } };
  }, { query: `?job=${JOB}` });
  await span(page, 'court').click();
  await settled();
  assert.equal(await page.locator('#detailFeedbackNote').inputValue(), 'Wrong court');
  await page.evaluate(() => restoreAnnotation('court'));
  await settled();
  assert.deepEqual(posts.filter(path => path === '/feedback'), [], 'the note was saved a second time');
  await span(page, 'court').click();
  assert.equal(await page.locator('#tooltip [data-rating="down"]').getAttribute('aria-pressed'), 'true');
  assert.equal(await page.locator('#tooltipNoteInput').inputValue(), 'Wrong court');
  assert.deepEqual(errors, []);
}

// The note is the reader's. The reason is the app's, so it is not shown as a quote.
async function insightsTellsNoteFromReason(browser) {
  const stub = server();
  const entry = { id: 'fb', rating: 'dismissed', comment: 'Wrong court', removal_reason: 'Removed as false positive', annotation_text: 'court', folio_label: 'Court', lineage: [] };
  const { page, errors } = await openApp(browser, call => !call.path.startsWith('/feedback/insights') ? stub.api(call) : { json: {
    total_feedback: 1, thumbs_up: 0, thumbs_down: 0, total_dismissed: 1, by_stage: {}, most_downvoted_concepts: [], most_dismissed_concepts: [], recent_feedback: [entry],
  } }, { query: `?job=${JOB}` });
  await page.locator('#tabbtn-insights').click();
  await page.locator('#tab-insights').getByText('Removed as false positive', { exact: true }).waitFor();
  assert.deepEqual(await page.locator('#tab-insights .insights-comment').allTextContents(), ['Wrong court']);
  assert.deepEqual(errors, []);
}

async function lateFailureLeavesNewJobAlone(browser) {
  let release;
  const gate = new Promise(resolve => { release = resolve; });
  const stub = server();
  const app = await openApp(browser, async call => {
    if (call.path.endsWith('/restore')) { await gate; return { status: 500, json: {} }; }
    return stub.api(call);
  }, { query: `?job=${JOB}` });
  const { page, settled } = app;
  await span(page, 'court').waitFor();
  await page.waitForFunction(() => !location.search.includes('job='));
  await removeTag(page, 'court');
  await notice(page, 'Tag removed');
  await page.getByRole('button', { name: 'Undo', exact: true }).click();
  await page.getByRole('button', { name: 'Clear', exact: true }).click();
  release();
  await settled();
  assert.equal(await page.getByText('The tag was not restored').count(), 0);
  assert.equal(await page.evaluate(() => _dismissedCache.court), undefined);
  assert.equal(page.url(), `${ORIGIN}/`);
}

async function undoKeepsRatingAndNote(browser) {
  const { page, job, settled } = await openJob(browser);
  await span(page, 'court').click();
  await page.locator('#tooltip [data-rating="up"]').click();
  await page.locator('#tooltipNoteInput').fill('Correct court');
  await page.locator('#tooltipNoteInput').blur();
  await settled();
  await removeTag(page, 'court');
  await notice(page, 'Tag removed');
  await page.getByRole('button', { name: 'Undo', exact: true }).click();
  await settled();
  const { state, feedback } = job.result.annotations[0];
  assert.deepEqual([state, feedback[0].rating, feedback[0].comment], ['confirmed', 'up', 'Correct court']);
}

// The page re-fetches a finished job after four seconds. A removal in flight must survive that.
async function removalSurvivesRefetch(browser) {
  let release;
  const gate = new Promise(resolve => { release = resolve; });
  const stub = server();
  const { page } = await openApp(browser, async call => {
    if (call.path.endsWith('/reject')) await gate;
    return stub.api(call);
  }, { query: `?job=${JOB}` });
  await span(page, 'court').waitFor();
  await removeTag(page, 'court');
  await page.evaluate(() => fetchFinalJob());
  await page.locator('[data-ann-id="court"][data-state="confirmed"]').waitFor();
  release();
  await page.locator('[data-ann-id="court"][data-state="rejected"]').waitFor();
  await notice(page, 'Tag removed');
}

run({
  removedTagKeepsItsNoteAfterReload, insightsTellsNoteFromReason,
  undoKeepsRatingAndNote, removalSurvivesRefetch,
  removedTagSurvivesReload, swapSurvivesNextEditAndReload, ratingAndNoteSurviveReload,
  failedEditsSaySo, failedNoteIsRetried, unratedNoteAsksForRating, lateFailureLeavesNewJobAlone,
});
