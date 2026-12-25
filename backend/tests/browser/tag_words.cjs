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

run({ namesStartWithTheWords });
