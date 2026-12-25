// Driven by backend/tests/test_control_names_browser.py.
const assert = require('node:assert/strict');
const { openApp, makeJob, makeTag, run } = require('./page_harness.cjs');

const TEXT = 'Tenant pays rent.';
const JOB_ID = '11111111-1111-4111-8111-111111111111';
const PROVIDERS = { openai: { display_name: 'OpenAI', requires_api_key: true, default_model: 'gpt-a' } };

async function openJob(browser) {
  const job = makeJob(JOB_ID, TEXT, { annotations: [makeTag(TEXT, 'Tenant', 'one', ['Lessee', 'Tenant'])] });
  const app = await openApp(browser, ({ path }) => {
    if (path === `/enrich/${JOB_ID}`) return { json: job };
    if (path === '/settings/providers') return { json: { providers: PROVIDERS, current: { provider: 'openai' } } };
    if (path === '/settings/known-models') return { json: { models: {} } };
    if (path === '/feedback') return { status: 201, json: {} };
    if (path.startsWith('/concepts/_')) return { json: { iri: 'https://example.org/Lessee', iri_hash: 'Lessee', label: 'Lessee', branch: 'Event', hierarchy_path: [], translations: {}, synonyms: [], related: [], examples: [], siblings: [], children: [], hierarchy_paths: [] } };
    return undefined;
  }, { query: `?job=${JOB_ID}` });
  await app.page.locator('.annotation-span').first().waitFor();
  await app.settled();
  return app;
}

async function ratingButtonsSayWhatTheyDo(browser) {
  const { page, errors } = await openJob(browser);
  await page.locator('.annotation-span').first().click();
  const popover = page.locator('#tooltip');
  const [up, down] = ['Thumbs up', 'Thumbs down'].map(name => popover.getByRole('button', { name }));
  assert.deepEqual([await up.getAttribute('aria-pressed'), await down.getAttribute('aria-pressed')], ['false', 'false']);
  await up.click();
  assert.deepEqual([await up.getAttribute('aria-pressed'), await down.getAttribute('aria-pressed')], ['true', 'false']);
  await popover.getByRole('textbox', { name: 'Note' }).waitFor();
  assert.deepEqual(errors, []);
}

async function fieldsHaveNames(browser) {
  const { page, errors, settled } = await openJob(browser);
  assert.equal(await page.getByRole('textbox', { name: 'Document text' }).count(), 1);
  assert.equal(await page.getByRole('button', { name: /^Theme: .*click for/ }).count(), 1);
  await page.locator('.annotation-span').first().click();
  await page.getByRole('textbox', { name: 'Concept notes' }).waitFor();
  assert.equal(await page.getByRole('textbox', { name: 'Annotation feedback note' }).count(), 1);
  await page.keyboard.press('Escape');
  await page.evaluate(() => openSettings());
  await settled();
  for (const [role, name] of [['radio', 'Use OpenAI'], ['textbox', 'OpenAI key'], ['combobox', 'OpenAI model'], ['button', 'Refresh OpenAI models']]) {
    assert.equal(await page.locator('#settingsModal').getByRole(role, { name }).count(), 1, `no ${role} named ${name}`);
  }
  assert.deepEqual(errors, []);
}

run({ ratingButtonsSayWhatTheyDo, fieldsHaveNames });
