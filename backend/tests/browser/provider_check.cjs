// "No AI provider configured" waits until the page knows. Driven by backend/tests/test_provider_check_browser.py.
const assert = require('node:assert/strict');
const { openApp, run } = require('./page_harness.cjs');

async function open(browser, { llm, isPublic = false, answer = true }) {
  const state = { submitted: null };
  let release;
  const held = new Promise(resolve => { release = resolve; });
  const { page, errors } = await openApp(browser, async ({ method, path, body }) => {
    if (path === '/health') return { json: { status: 'ok' } };
    if (path === '/health/detail') { if (!answer) await held; return { json: { llm } }; }
    if (path === '/settings' && method === 'GET') return { json: { require_user_api_key: isPublic, llm_provider: 'openai', llm_model: 'gpt-a' } };
    if (path === '/settings/providers') return { json: { providers: { openai: { display_name: 'OpenAI', requires_api_key: true } } } };
    if (path === '/settings/known-models') return { json: { models: { openai: [{ id: 'gpt-a', name: 'gpt-a' }] } } };
    if (path === '/enrich' && method === 'POST') { state.submitted = body; return { status: 500, json: { detail: 'stop here' } }; }
    return undefined;
  });
  await page.waitForFunction(p => _requireUserKey === p && document.getElementById('providerSelect').value === 'openai', isPublic);
  await page.locator('#docInput').fill('Tenant shall indemnify Landlord.');
  return { page, errors, state, release };
}

const banner = page => page.locator('#llmBanner').isVisible();

async function slowCheckDoesNotStopTheRun(browser) {
  const { page, errors, state, release } = await open(browser, { llm: { status: 'configured', provider: 'openai', model: 'gpt-a' }, answer: false });
  await page.locator('#enrichBtn').click();
  await page.waitForTimeout(500);
  assert.equal(await banner(page), false, 'the page said no provider was configured before it knew');
  assert.equal(state.submitted?.llm_provider, 'openai', 'the click was lost');
  release();
  assert.deepEqual(errors, []);
}

async function missingProviderIsStillExplained(browser) {
  const { page, state } = await open(browser, { llm: { status: 'no_api_key', provider: 'openai', model: 'gpt-a' } });
  await page.waitForFunction(() => document.querySelector('#chipLLM .chip-dot').classList.contains('orange'));
  await page.locator('#enrichBtn').click();
  assert.equal(await banner(page), true);
  assert.equal(state.submitted, null);
}

async function missingBrowserKeyIsExplainedAtOnce(browser) {
  const { page, state, release } = await open(browser, { llm: { status: 'no_api_key' }, isPublic: true, answer: false });
  await page.locator('#enrichBtn').click();
  assert.equal(await banner(page), true);
  assert.match(await page.locator('#llmBanner').innerText(), /Add your API key/);
  assert.equal(state.submitted, null);
  release();
}

run({ slowCheckDoesNotStopTheRun, missingProviderIsStillExplained, missingBrowserKeyIsExplainedAtOnce });
