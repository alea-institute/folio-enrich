// Driven by backend/tests/test_stale_document_browser.py.
const assert = require('node:assert/strict');
const { openApp, run } = require('./page_harness.cjs');

// Two demos stand in for two documents. Their files hold the real job ids.
async function openTwoDocuments(browser, { concept = () => ({ status: 404, json: {} }), insights } = {}) {
  const feedback = [];
  const app = await openApp(browser, ({ method, path, body }) => {
    if (path === '/feedback' && method === 'POST') { feedback.push(body); return { status: 201, json: {} }; }
    if (path.startsWith('/feedback/insights/')) return insights?.(path.split('/').pop());
    if (path.startsWith('/concepts/_')) return concept();
  }, { query: '?demo=employment' });
  const { page } = app;
  await page.locator('.annotation-span').first().waitFor();
  const jobId = () => page.evaluate(() => currentJobId);
  const openSecond = async () => {
    const first = await jobId();
    await page.evaluate(() => { void loadDemoExemplar('merger'); });
    await page.waitForFunction(id => currentJobId !== id, first);
  };
  return { ...app, feedback, jobId, openSecond };
}

async function conceptPanelLeavesWithItsDocument(browser) {
  const { page, errors, openSecond } = await openTwoDocuments(browser);
  await page.locator('.annotation-span').first().click();
  await page.locator('#detailContent .detail-name').waitFor();
  await openSecond();
  assert.equal(await page.locator('#detailContent').isVisible(), false, 'the first document\'s concept stayed open');
  assert.equal(await page.locator('#detailEmpty').innerText(), 'Click an annotation to view concept details');
  assert.deepEqual(errors, []);
}

async function countsCoverOneDocument(browser) {
  const { page, errors, openSecond } = await openTwoDocuments(browser);
  // Both documents tag this concept, so a count over both documents is too high.
  await openSecond();
  const shared = await page.evaluate(async () => {
    const first = (await (await fetch('/static/demos/employment.json')).json()).cache.job.result.annotations;
    const seen = new Set(first.map(tag => tag.concepts[0]?.folio_iri));
    const uses = {};
    for (const tag of accumulatedAnnotations) if (tag.state !== 'rejected') (uses[tag.concepts[0]?.folio_iri] ??= []).push(tag.id);
    const [iri, ids] = Object.entries(uses).find(([key, list]) => seen.has(key) && list.length > 1
      && document.querySelector(`.annotation-span[data-multi-count="1"][data-ann-id="${list[0]}"]`));
    return { iri, id: ids[0], count: ids.length };
  });
  await page.locator(`.annotation-span[data-ann-id="${shared.id}"]`).first().click();
  await page.locator('#detailContent .detail-name').waitFor();
  assert.equal(await page.locator('#detailBulkDismissBtn').innerText(), `Remove all ${shared.count}`);
  assert.deepEqual(errors, []);
}

async function backClosesThePopoverAndKeepsItsNote(browser) {
  const { page, errors, feedback, jobId, openSecond } = await openTwoDocuments(browser);
  await openSecond();
  const second = await jobId();
  await page.locator('.annotation-span[data-multi-count="1"]').first().click();
  await page.locator('#tooltip [data-rating="up"]').click();
  await page.locator('#tooltipNoteInput').fill('Check this one');
  await page.goBack();
  await page.waitForFunction(id => currentJobId !== id, second);
  assert.equal(await page.locator('#tooltip.visible').count(), 0, 'a popover from the other document stayed open');
  assert.deepEqual([...new Set(feedback.map(item => item.job_id))], [second]);
  assert.equal(feedback.at(-1).comment, 'Check this one');
  assert.deepEqual(errors, []);
}

async function insightsFollowTheDocument(browser) {
  const names = {};
  const insights = id => {
    names[id] ??= `Concept ${Object.keys(names).length + 1}`;
    return { json: { total_feedback: 1, thumbs_up: 0, thumbs_down: 1, total_dismissed: 0, by_stage: {},
      most_downvoted_concepts: [{ folio_label: names[id], downvotes: 1 }], recent_feedback: [] } };
  };
  const { page, errors, openSecond } = await openTwoDocuments(browser, { insights });
  await page.locator('#tabbtn-insights').click();
  await page.locator('#insightsPanel').getByText('Concept 1').waitFor();
  await openSecond();
  await page.locator('#insightsPanel').getByText('Concept 2').waitFor();
  assert.equal(await page.locator('#insightsPanel').getByText('Concept 1').count(), 0);
  assert.deepEqual(errors, []);
}

async function loadFailureDoesNotOutliveItsConcept(browser) {
  const { page, errors } = await openTwoDocuments(browser);
  await page.evaluate(() => loadConceptDetail('https://example.org/missing'));
  await page.locator('#detailEmpty').getByText('Failed to load concept details').waitFor();
  await page.evaluate(() => clearAll());
  assert.equal(await page.locator('#detailEmpty').innerText(), 'Click an annotation to view concept details');
  assert.deepEqual(errors, []);
}

run({
  conceptPanelLeavesWithItsDocument, countsCoverOneDocument, backClosesThePopoverAndKeepsItsNote,
  insightsFollowTheDocument, loadFailureDoesNotOutliveItsConcept,
});
