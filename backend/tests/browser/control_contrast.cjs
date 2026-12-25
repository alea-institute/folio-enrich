// Driven by backend/tests/test_control_contrast_browser.py.
const assert = require('node:assert/strict');
const { openApp, makeJob, makeTag, run } = require('./page_harness.cjs');
const { contrasts } = require('./contrast.cjs');

const TEXT = 'Rent was paid by Ada Lovelace.';
const JOB_ID = '11111111-1111-4111-8111-111111111111';
const span = word => ({ start: TEXT.indexOf(word), end: TEXT.indexOf(word) + word.length, text: word, sentence_text: TEXT });
const link = entity_type => ({ entity_type, folio_label: 'Linked' });

const JOB = makeJob(JOB_ID, TEXT, {
  annotations: [makeTag(TEXT, 'Rent', 'tag', ['Rent'])],
  individuals: [
    { id: 'ada', name: 'Ada Lovelace', mention_text: 'Ada Lovelace', individual_type: 'named_entity', confidence: 0.9, span: span('Ada Lovelace') },
    { id: 'case', name: '1 U.S. 1', mention_text: 'paid', individual_type: 'legal_citation', confidence: 0.9, span: span('paid') },
  ],
  properties: [{ id: 'paid', property_text: 'paid', folio_label: 'paid by', confidence: 0.9, source: 'llm', match_type: 'preferred', span: span('paid') }],
  triples: [{ subject: 'Ada Lovelace', predicate: 'paid', object: 'Rent', voice: 'passive', sentence: TEXT,
    subject_links: [link('individual'), link('concept')], predicate_links: [link('property')], object_links: [link('concept')] }],
});

async function readable(browser, theme, ontology = 'folio') {
  const { page, errors, settled } = await openApp(browser, ({ path }) => (path === `/enrich/${JOB_ID}` ? { json: JOB } : undefined), { query: `?job=${JOB_ID}` });
  await page.locator('.annotation-span').first().waitFor();
  await settled();
  await page.evaluate(([name, id]) => {
    setTheme(name);
    document.documentElement.dataset.ontology = id;
    _showUndoToast('Tag removed', () => {}, null, 0);
  }, [theme, ontology]);
  if (await page.locator('#demoToggleBtn').getAttribute('aria-pressed') !== 'true') await page.locator('#demoToggleBtn').click();
  await page.waitForTimeout(350);
  const words = await contrasts(page, '#enrichBtn, .header-btn.btn-primary, #demoToggleBtn, #undoToast button');
  // Symbols need 3:1, words 4.5:1.
  const symbols = await contrasts(page, '.chip-gear, .chip-caret, .ont-caret');
  for (const [tab, parts] of [['triples', '.triple-item > span:not([style*="text-dim"]), .triple-item > span > span'], ['individuals', '.ind-type-badge'], ['properties', '.prop-label-badge']]) {
    await page.evaluate(name => activateTab(document.querySelector(`.tab[data-tab="${name}"]`), name), tab);
    const found = await contrasts(page, `#tab-${tab} ${parts}`);
    assert.ok(found.length, `nothing was measured on ${tab}`);
    words.push(...found);
  }
  assert.ok(words.length > 8 && symbols.length > 1, 'too little was measured');
  assert.deepEqual([...words.filter(item => item.ratio < 4.5), ...symbols.filter(item => item.ratio < 3)], [], `${theme} ${ontology}`);
  assert.deepEqual(errors, []);
}

const darkThemeIsReadable = browser => readable(browser, 'dark');
const lightThemeIsReadable = browser => readable(browser, 'light');
const mixedThemeIsReadable = browser => readable(browser, 'mixed');
const canonIsReadableInDark = browser => readable(browser, 'dark', 'canon');

run({ darkThemeIsReadable, lightThemeIsReadable, mixedThemeIsReadable, canonIsReadableInDark });
