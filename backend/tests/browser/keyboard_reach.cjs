// Driven by backend/tests/test_keyboard_reach_browser.py.
const assert = require('node:assert/strict');
const { openApp, makeJob, makeTag, run } = require('./page_harness.cjs');

const TEXT = 'Tenant pays rent to Ada Lovelace in Boston.';
const JOB_ID = '11111111-1111-4111-8111-111111111111';
const span = word => ({ start: TEXT.indexOf(word), end: TEXT.indexOf(word) + word.length, text: word, sentence_text: TEXT });

async function openJob(browser) {
  const job = makeJob(JOB_ID, TEXT, {
    annotations: [makeTag(TEXT, 'Tenant', 'tag', ['Lessee'])],
    individuals: [{ id: 'ada', name: 'Ada Lovelace', mention_text: 'Ada Lovelace', individual_type: 'named_entity', confidence: 0.9, span: span('Ada Lovelace'), class_links: [{ annotation_id: 'tag', folio_label: 'Lessee' }] }],
    properties: [{ id: 'pays', property_text: 'pays', folio_label: 'paid by', confidence: 0.9, source: 'aho_corasick', match_type: 'preferred', span: span('pays') }],
    metadata: { extracted_fields: { court: 'Suffolk Superior Court' } },
  });
  const app = await openApp(browser, ({ path }) => (path === `/enrich/${JOB_ID}` ? { json: job } : undefined), { query: `?job=${JOB_ID}` });
  await app.page.locator('.annotation-span').first().waitFor();
  await app.settled();
  const press = async (locator, key = 'Enter') => {
    await locator.focus();
    assert.ok(await locator.evaluate(element => element === document.activeElement), `${locator} cannot take focus`);
    await app.page.keyboard.press(key);
  };
  return { ...app, press };
}

async function layerButtonsWork(browser) {
  const { page, errors, press } = await openJob(browser);
  const pos = page.getByRole('button', { name: 'Parts of Speech' });
  await press(pos);
  assert.equal(await pos.getAttribute('aria-pressed'), 'true');
  await press(pos, ' ');
  assert.equal(await pos.getAttribute('aria-pressed'), 'false');
  await page.locator('#chipAnnotations').click();
  const nouns = page.locator('.layer-chip[data-layer="concepts"]');
  await press(nouns);
  assert.equal(await nouns.getAttribute('aria-pressed'), 'false');
  assert.equal(await page.locator('.annotation-span.layer-off').count(), 1);
  assert.deepEqual(errors, []);
}

async function everyMarkOpensItsPopover(browser) {
  const { page, errors, press } = await openJob(browser);
  for (const [name, text] of [['Ada Lovelace, individual', 'Ada Lovelace'], ['pays: paid by, property', 'paid by']]) {
    await press(page.getByRole('button', { name }));
    await page.locator('#tooltip.visible').getByText(text).first().waitFor();
    await page.keyboard.press('Escape');
    await page.locator('#tooltip.visible').waitFor({ state: 'detached' });
  }
  assert.deepEqual(errors, []);
}

async function cardsAndGroupsWork(browser) {
  const { page, errors, press } = await openJob(browser);
  await page.locator('.tab[data-tab="metadata"]').click();
  const group = page.locator('.meta-group-header').first();
  await press(group);
  assert.equal(await group.getAttribute('aria-expanded'), 'false');
  assert.equal(await page.locator('.meta-group-body').first().isVisible(), false);
  for (const [tab, card] of [['individuals', '#tab-individuals .ind-card'], ['properties', '#tab-properties .prop-card']]) {
    await page.locator(`.tab[data-tab="${tab}"]`).click();
    await press(page.locator(card).first());
    await page.locator('#tab-annotated.active').waitFor();
  }
  assert.deepEqual(errors, []);
}

async function inputPanelClosesAndOpens(browser) {
  const { page, errors, press } = await openJob(browser);
  await press(page.getByRole('button', { name: 'Collapse input panel' }));
  assert.ok(await page.locator('#mainLayout.left-collapsed').count());
  await page.waitForFunction(() => document.activeElement.matches('.left-collapse-strip'));
  await page.keyboard.press('Enter');
  assert.equal(await page.locator('#mainLayout.left-collapsed').count(), 0);
  assert.ok(await page.evaluate(() => document.activeElement.matches('.left-edge-handle')));
  assert.deepEqual(errors, []);
}

async function documentTypesWork(browser) {
  const { page, errors } = await openApp(browser, ({ path }) => (path === '/synthetic/types'
    ? { json: { types: { Contracts: ['Lease', 'NDA'], Pleadings: ['Complaint'] } } } : undefined));
  await page.evaluate(() => openSynthetic());
  const category = page.locator('#docTypeTree').getByRole('button', { name: 'Contracts' });
  const lease = page.locator('#docTypeTree').getByRole('button', { name: 'Lease' });
  await category.waitFor();
  assert.equal(await category.getAttribute('aria-expanded'), 'false');
  await category.focus();
  await page.keyboard.press('Enter');
  assert.equal(await category.getAttribute('aria-expanded'), 'true');
  await page.keyboard.press('Tab');
  assert.ok(await lease.evaluate(element => element === document.activeElement), 'Tab skipped the first type');
  await page.keyboard.press(' ');
  assert.equal(await lease.getAttribute('aria-pressed'), 'true');
  assert.equal(await page.evaluate(() => selectedDocType), 'Lease');
  assert.equal(await page.locator('#docTypeTree').getByRole('button', { name: 'NDA' }).getAttribute('aria-pressed'), 'false');
  assert.deepEqual(errors, []);
}

run({ layerButtonsWork, everyMarkOpensItsPopover, cardsAndGroupsWork, inputPanelClosesAndOpens, documentTypesWork });
