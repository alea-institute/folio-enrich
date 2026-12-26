// The saved provider and model outlast a submit, even one the page has not loaded or listed.
// Driven by backend/tests/test_keep_model_browser.py.
const assert = require('node:assert/strict');
const { openApp, run } = require('./page_harness.cjs');

const PROVIDERS = { openai: { display_name: 'OpenAI', requires_api_key: true, default_model: 'gpt-a', api_key_set: true } };

function server({ model, slow = false, isPublic = false }) {
  const state = { saved: { llm_provider: 'openai', llm_model: model }, submitted: null };
  let release;
  const held = new Promise(resolve => { release = resolve; });
  const api = async ({ method, path, body }) => {
    if (path === '/settings' && method === 'PUT') { Object.assign(state.saved, body); return { json: { status: 'ok' } }; }
    if (path === '/enrich' && method === 'POST') { state.submitted = body; return { status: 500, json: { detail: 'stop here' } }; }
    if (slow && path.startsWith('/settings')) await held;
    if (path === '/settings') return { json: { require_user_api_key: isPublic, ...state.saved } };
    if (path === '/settings/providers') return { json: { providers: PROVIDERS, current: { provider: 'openai', model: state.saved.llm_model } } };
    if (path === '/settings/known-models') return { json: { models: { openai: [{ id: 'gpt-a', name: 'gpt-a' }, { id: 'gpt-b', name: 'gpt-b' }] } } };
    return undefined;
  };
  return { api, state, release };
}

async function submit(page, state) {
  await page.evaluate(() => { _llmBannerDismissed = true; });
  await page.locator('#docInput').fill('Tenant shall indemnify Landlord.');
  await page.locator('#enrichBtn').click();
  for (let i = 0; i < 100 && !state.submitted; i += 1) await page.waitForTimeout(50);
  assert.ok(state.submitted, 'nothing was submitted');
}

async function unlistedModelIsKept(browser) {
  const { api, state } = server({ model: 'gpt-new' });
  const { page, errors } = await openApp(browser, api);
  await page.waitForFunction(() => document.getElementById('providerSelect').value === 'openai' && document.getElementById('modelSelect').options.length > 1);
  await page.waitForTimeout(200);
  await submit(page, state);
  assert.equal(state.saved.llm_model, 'gpt-new', 'submitting replaced the saved model');
  assert.equal(state.submitted.llm_model, 'gpt-new');
  assert.deepEqual(errors, []);
}

async function unlistedModelIsKeptBySettings(browser) {
  const { api, state } = server({ model: 'gpt-new' });
  const { page, errors } = await openApp(browser, api);
  await page.waitForFunction(() => document.getElementById('modelSelect').options.length > 1);
  await page.waitForTimeout(200);
  await page.evaluate(() => openSettings());
  await page.waitForFunction(() => document.querySelector('#settingsModel_openai')?.options.length > 1);
  assert.equal(await page.locator('#settingsModel_openai').inputValue(), 'gpt-new');
  await page.evaluate(() => saveSettings());
  assert.equal(state.saved.llm_model, 'gpt-new', 'saving Settings replaced the model');
  assert.equal(await page.locator('#modelSelect').inputValue(), 'gpt-new');
  assert.deepEqual(errors, []);
}

async function earlySubmitKeepsTheProvider(browser) {
  const { api, state, release } = server({ model: 'gpt-b', slow: true });
  const { page, errors } = await openApp(browser, api);
  await submit(page, state);
  assert.deepEqual(state.saved, { llm_provider: 'openai', llm_model: 'gpt-b' }, 'an early submit erased the saved provider');
  release();
  assert.deepEqual(errors, []);
}

async function listedModelIsStillSaved(browser) {
  const { api, state } = server({ model: 'gpt-a' });
  const { page } = await openApp(browser, api);
  await page.waitForFunction(() => document.getElementById('modelSelect').options.length > 1);
  await page.waitForTimeout(200);
  await page.evaluate(() => { document.getElementById('modelSelect').value = 'gpt-b'; });
  await submit(page, state);
  assert.equal(state.saved.llm_model, 'gpt-b');
  assert.equal(state.submitted.llm_model, 'gpt-b');
}

run({ unlistedModelIsKept, unlistedModelIsKeptBySettings, earlySubmitKeepsTheProvider, listedModelIsStillSaved });
