// Driven by backend/tests/test_settings_save_browser.py.
const assert = require('node:assert/strict');
const { openApp, run } = require('./page_harness.cjs');

const PROVIDERS = {
  openai: { display_name: 'OpenAI', requires_api_key: true, default_model: 'gpt-a' },
  ollama: { display_name: 'Ollama', requires_api_key: false, default_model: 'local' },
};

async function openSettings(browser, { provider = 'openai', put = () => ({ json: {} }), get = () => ({ json: { translation_matching_enabled: true } }) } = {}) {
  const saved = [];
  const app = await openApp(browser, ({ method, path, body }) => {
    if (path === '/settings/providers') return { json: { providers: PROVIDERS, current: { provider } } };
    if (path === '/settings/known-models') return { json: { models: {} } };
    if (path === '/ollama/status') return { json: { status: 'running', version: '1', models: ['local'], missing_models: [] } };
    if (path === '/ollama/tier-config') return { json: { tasks: {} } };
    if (path !== '/settings') return undefined;
    if (method === 'GET') return get();
    saved.push(body);
    return put();
  });
  const { page, settled } = app;
  await settled();
  await page.evaluate(() => openSettings());
  await settled();
  return { ...app, saved };
}

const isOpen = page => page.locator('#settingsModal').isVisible();

async function refusedSaveStaysOpen(browser) {
  let put = { status: 500, json: { detail: 'disk full' } };
  const { page, errors, saved } = await openSettings(browser, { put: () => put });
  await page.locator('#settingsModal .btn-save').click();
  await page.locator('#infoToast').getByText('Settings not saved. Try again.').waitFor();
  assert.equal(await isOpen(page), true, 'the dialog closed over a failed save');
  put = 'abort';
  await page.locator('#settingsModal .btn-save').click();
  await page.waitForFunction(() => document.querySelectorAll('#infoToast[role="alert"]').length === 1);
  assert.equal(await isOpen(page), true);
  put = { json: {} };
  await page.locator('#settingsModal .btn-save').click();
  await page.locator('#settingsModal').waitFor({ state: 'hidden' });
  assert.equal(saved.length, 3);
  assert.deepEqual(errors, []);
}

async function blankModelSaysWhatToDo(browser) {
  const detail = 'Choose a model, then save again. The saved settings did not change.';
  const { page, errors } = await openSettings(browser, { put: () => ({ status: 422, json: { detail } }) });
  await page.locator('#settingsModal .btn-save').click();
  await page.locator('#infoToast').getByText(detail).waitFor();
  assert.equal(await isOpen(page), true);
  assert.deepEqual(errors, []);
}

async function localModelSettingsSave(browser) {
  const { page, errors, saved } = await openSettings(browser, { provider: 'ollama' });
  await page.locator('#translationMatchingEnabled').uncheck();
  await page.locator('#ollamaTierSimple').fill('tiny:1b');
  await page.locator('#settingsModal .btn-save').click();
  await page.locator('#settingsModal').waitFor({ state: 'hidden' });
  assert.equal(saved.length, 1, 'nothing was saved');
  assert.equal(saved[0].translation_matching_enabled, false);
  assert.equal(saved[0].ollama_model_simple, 'tiny:1b');
  assert.equal('llm_provider' in saved[0], false, 'no card was chosen, so the provider must not change');
  assert.equal(await page.locator('#providerSelect').inputValue(), 'ollama');
  assert.deepEqual(errors, []);
}

async function unknownOptionIsNotOverwritten(browser) {
  const { page, errors, saved } = await openSettings(browser, { get: () => ({ status: 503, json: {} }) });
  await page.locator('#settingsModal .btn-save').click();
  await page.locator('#settingsModal').waitFor({ state: 'hidden' });
  assert.equal('translation_matching_enabled' in saved[0], false, 'a setting that never loaded was sent as off');
  assert.deepEqual(errors, []);
}

run({ blankModelSaysWhatToDo, refusedSaveStaysOpen, localModelSettingsSave, unknownOptionIsNotOverwritten });
