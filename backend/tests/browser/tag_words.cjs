// Driven by backend/tests/test_tag_words_browser.py.
const assert = require('node:assert/strict');
const { openApp, makeJob, makeTag, run } = require('./page_harness.cjs');

const TEXT = 'Tenant pays the rent.';
const JOB_ID = '11111111-1111-4111-8111-111111111111';

async function namesStartWithTheWords(browser) {
  const job = makeJob(JOB_ID, TEXT, {
    annotations: [makeTag(TEXT, 'Tenant', 'party', ['Lessee']), makeTag(TEXT, 'rent', 'rent', ['Rent'])],
    properties: [{ id: 'pays', property_text: 'pays', folio_label: 'paid by', confidence: 0.9, source: 'llm', match_type: 'preferred',
      span: { start: 7, end: 11, text: 'pays', sentence_text: TEXT } }],
  });
  const { page, errors } = await openApp(browser, ({ path }) => (path === `/enrich/${JOB_ID}` ? { json: job } : undefined), { query: `?job=${JOB_ID}` });
  await page.locator('.annotation-span').first().waitFor();
  const names = await page.locator('#annotatedText [role="button"]').evaluateAll(tags => tags.map(tag => tag.getAttribute('aria-label')));
  assert.deepEqual(names, ['Tenant: Lessee', 'pays: paid by, property', 'Rent']);
  assert.deepEqual(errors, []);
}

// Where tags overlap, a tag is drawn in pieces. Read in order, the names give the text once.
async function overlappingTagsReadOnce(browser) {
  const text = 'The commercial lease agreement binds Acme Corp now.';
  const span = word => ({ start: text.indexOf(word), end: text.indexOf(word) + word.length, text: word });
  const job = makeJob(JOB_ID, text, {
    annotations: [makeTag(text, 'commercial lease agreement', 'whole', ['Contract']), makeTag(text, 'lease', 'part', ['Lease'])],
    properties: [{ id: 'binds', property_text: 'binds', folio_label: 'bound by', confidence: 0.9, source: 'llm', match_type: 'preferred', span: span('binds') }],
    individuals: [{ id: 'acme', name: 'Acme Corporation', mention_text: 'Acme Corp', individual_type: 'named_entity', confidence: 0.9, class_links: [], span: span('Acme Corp') }],
  });
  const { page, errors } = await openApp(browser, ({ path }) => (path === `/enrich/${JOB_ID}` ? { json: job } : undefined), { query: `?job=${JOB_ID}` });
  await page.locator('.annotation-span').first().waitFor();
  const read = await page.locator('#annotatedText').evaluate(box => [...box.childNodes]
    .map(part => (part.nodeType === Node.TEXT_NODE ? part.data : `[${part.getAttribute('aria-label')}]`)).join(''));
  assert.equal(read, 'The [commercial: Contract][lease: Contract][agreement: Contract] '
    + '[binds: bound by, property] [Acme Corp: Acme Corporation, individual] now.');
  assert.deepEqual(errors, []);
}

run({ namesStartWithTheWords, overlappingTagsReadOnce });
