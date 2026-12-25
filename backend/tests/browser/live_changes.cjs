// Driven by backend/tests/test_live_changes_browser.py.
const assert = require('node:assert/strict');
const { openApp, makeTag, run } = require('./page_harness.cjs');

const TEXT = 'Acme Corporation claimed damages in the court.';
const ID = '11111111-1111-4111-8111-111111111111';
const spanOf = value => ({ start: TEXT.indexOf(value), end: TEXT.indexOf(value) + value.length, text: value });
const person = (id, name, extra = {}) => ({
  id, name, mention_text: name, individual_type: 'named_entity', span: spanOf(name), class_links: [], confidence: 0.9, ...extra,
});
const claimed = { id: 'claimed', property_text: 'claimed', folio_label: 'Claimed', folio_iri: 'https://example.org/claimed', span: spanOf('claimed'), confidence: 0.9 };
const triple = (id, object) => ({
  id, subject: 'Acme Corporation', predicate: 'claimed', object, sentence: TEXT, sentence_index: 0, voice: 'active',
  normalized: false, confidence: 0.9, source: 'spacy', subject_links: [], predicate_links: [], object_links: [],
});

// Play *events*, then hold the final job so only the stream shapes the page.
async function watch(browser, events, options) {
  const body = [['status', { status: 'enriching', canonical_text: TEXT }], ...events, ['complete', { status: 'completed', total_annotations: 1 }]]
    .map(([event, data]) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`).join('');
  const { page, errors } = await openApp(browser, async ({ method, path }) => {
    if (method === 'POST' && path === '/enrich') return { status: 202, json: { job_id: ID, status: 'pending', post_job: null } };
    if (path.endsWith('/stream')) return { contentType: 'text/event-stream', body };
    if (path === `/enrich/${ID}`) return 'handled';
  }, options);
  await page.evaluate(() => { _llmBannerDismissed = true; });
  await page.evaluate(text => { document.getElementById('docInput').value = text; submitEnrichment(); }, TEXT);
  await page.locator('#statusText').filter({ hasText: 'Completed' }).waitFor();
  await page.locator('#annotatedText').getByText('damages').waitFor();
  return { page, errors };
}

const tag = extra => makeTag(TEXT, 'damages', 'tag', ['Damages'], extra);

async function droppedItemsLeaveThePage(browser) {
  const { page, errors } = await watch(browser, [
    ['annotation', tag()],
    ['individual_added', person('long', 'Acme Corporation')],
    ['individual_added', person('court', 'court')],
    ['property_added', claimed],
    ['triple_added', triple('keep', 'damages')],
    ['triple_added', triple('drop', 'the court')],
    ['individual_removed', { id: 'court' }],
    ['individual_removed', { id: 'never-sent' }],
    ['property_removed', { id: 'claimed' }],
    ['triple_removed', { id: 'drop' }],
  ]);
  assert.equal(await page.locator('#annotatedText .individual-span').count(), 1);
  assert.equal(await page.locator('#annotatedText .property-span').count(), 0);
  assert.match(await page.locator('#tab-individuals').textContent(), /Acme Corporation/);
  assert.doesNotMatch(await page.locator('#tab-individuals').textContent(), /court/);
  assert.doesNotMatch(await page.locator('#tab-properties').textContent(), /claimed/i);
  assert.deepEqual(await page.evaluate(() => accumulatedTriples.map(item => item.id)), ['keep']);
  assert.deepEqual(errors, []);
}

async function changedItemsReplaceTheOldOnes(browser) {
  const { page, errors } = await watch(browser, [
    ['annotation', tag()],
    ['individual_added', person('long', 'Acme Corporation')],
    ['individual_added', person('long', 'Acme Corporation', { name: 'Acme Corporation (Delaware)' })],
    ['annotation_update', makeTag(TEXT, 'damages', 'tag', ['Money Damages'])],
  ]);
  const people = await page.locator('#tab-individuals').textContent();
  assert.match(people, /Acme Corporation \(Delaware\)/);
  assert.equal(await page.locator('#annotatedText .individual-span').count(), 1);
  assert.deepEqual(await page.evaluate(() => accumulatedAnnotations.map(item => item.concepts[0].folio_label)), ['Money Damages']);
  assert.deepEqual(errors, []);
}

run({ droppedItemsLeaveThePage, changedItemsReplaceTheOldOnes });
