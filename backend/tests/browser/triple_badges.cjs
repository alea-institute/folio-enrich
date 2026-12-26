// Driven by backend/tests/test_triple_badges_browser.py.
const assert = require('node:assert/strict');
const { openApp, makeJob, makeTag, run } = require('./page_harness.cjs');

const TEXT = 'Tenant pays rent.';
const JOB_ID = '11111111-1111-4111-8111-111111111111';
const links = count => Array.from({ length: count }, (_, i) => ({ entity_type: i % 2 ? 'concept' : 'individual', folio_label: `Link ${i}` }));

async function badgesStayInside(browser, viewport) {
  const job = makeJob(JOB_ID, TEXT, {
    annotations: [makeTag(TEXT, 'Tenant', 'tag', ['Lessee'])],
    triples: [{ subject: 'Tenant', predicate: 'pays', object: 'rent', sentence: TEXT, subject_links: links(60), object_links: links(3) }],
  });
  const { page, errors } = await openApp(browser, ({ path }) => (path === `/enrich/${JOB_ID}` ? { json: job } : undefined), { query: `?job=${JOB_ID}`, viewport });
  await page.locator('.annotation-span').first().waitFor();
  await page.locator('.tab[data-tab="triples"]').click();
  const card = await page.locator('.triple-item').boundingBox();
  const badges = await page.locator('.triple-item span[title]').evaluateAll(all => all.map(badge => badge.getBoundingClientRect().right));
  assert.equal(badges.length, 63);
  assert.ok(Math.max(...badges) <= card.x + card.width, `a badge ends at ${Math.max(...badges)}, outside the card's ${card.x + card.width}`);
  assert.deepEqual(errors, []);
}

// A phrase links to each tag it covers. Ten tags for one concept are one badge, not ten.
async function eachConceptShowsOnce(browser) {
  const link = (entity_type, label, iri) => ({ entity_type, folio_label: label, folio_iri: iri, entity_id: `${Math.random()}` });
  const many = (...link_) => Array.from({ length: 10 }, () => link(...link_));
  const triple = {
    subject: 'Tenant', predicate: 'pays', object: 'rent', sentence: TEXT,
    subject_links: [...many('concept', 'Lessee', 'https://example.org/lessee'), ...many('individual', 'Tenant', null),
      link('concept', 'Lessee', 'https://example.org/other-lessee')],
    predicate_links: many('property', 'paid', 'https://example.org/paid'),
    object_links: many('concept', 'Lessee', 'https://example.org/lessee'),
  };
  const job = makeJob(JOB_ID, TEXT, { annotations: [makeTag(TEXT, 'Tenant', 'tag', ['Lessee'])], triples: [triple] });
  const { page } = await openApp(browser, ({ path }) => (path === `/enrich/${JOB_ID}` ? { json: job } : undefined), { query: `?job=${JOB_ID}` });
  await page.locator('.annotation-span').first().waitFor();
  await page.locator('.tab[data-tab="triples"]').click();
  assert.deepEqual(await page.locator('.triple-item span[title]').evaluateAll(all => all.map(badge => badge.title)),
    ['Concept: Lessee', 'Individual: Tenant', 'Concept: Lessee', 'Property: paid', 'Concept: Lessee']);
}

const desktopBadgesStayInside = browser => badgesStayInside(browser, { width: 1280, height: 800 });
const phoneBadgesStayInside = browser => badgesStayInside(browser, { width: 390, height: 844 });

run({ eachConceptShowsOnce, desktopBadgesStayInside, phoneBadgesStayInside });
