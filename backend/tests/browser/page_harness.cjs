// Shared scaffold for browser scenarios: serves the real frontend/index.html and
// answers its API calls from a scenario's own `api` function. No backend or port.
//
// argv: <playwright module path> <frontend dir> <scenario name>
const fs = require('node:fs');
const path = require('node:path');

const [modulePath, frontend, scenarioName] = process.argv.slice(2);
const ORIGIN = 'http://folio-enrich.test';
const TYPES = { '.js': 'text/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.json': 'application/json' };

function staticFile(pathname) {
  if (pathname === '/') return { contentType: 'text/html', body: fs.readFileSync(path.join(frontend, 'index.html')) };
  const file = path.join(frontend, pathname.replace(/^\/static\//, ''));
  if (!pathname.startsWith('/static/') || !file.startsWith(frontend) || !fs.existsSync(file)) return null;
  return { contentType: TYPES[path.extname(file)] || 'application/octet-stream', body: fs.readFileSync(file) };
}

// `api({ method, path, body, route })` returns { status, json } or { status, body, contentType },
// 'abort' for a dropped connection, 'handled' when it answered the route itself, or
// undefined for "not stubbed" (404).
async function openApp(browser, api, { query = '', viewport = { width: 1400, height: 900 }, context: contextOptions } = {}) {
  const context = await browser.newContext({ viewport, ...contextOptions });
  const errors = [];
  const requests = [];
  let pending = 0;
  context.on('page', page => page.on('pageerror', error => errors.push(error.message)));
  await context.route('**/*', async route => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.origin !== ORIGIN) return route.fulfill({ status: 404, body: '' });
    const file = staticFile(url.pathname);
    if (file) return route.fulfill({ status: 200, ...file });
    const call = { method: request.method(), path: url.pathname, body: request.postDataJSON?.() ?? null, route };
    requests.push(call);
    pending += 1;
    try {
      const answer = await api(call);
      if (answer === 'handled') return;
      if (answer === 'abort') return await route.abort();
      if (!answer) return await route.fulfill({ status: 404, contentType: 'application/json', body: '{"detail":"Not stubbed"}' });
      const { status = 200, json, body = JSON.stringify(json), contentType = 'application/json' } = answer;
      return await route.fulfill({ status, contentType, body });
    } finally {
      pending -= 1;
    }
  });
  const page = await context.newPage();
  page.setDefaultTimeout(8000);
  await page.goto(`${ORIGIN}/${query}`);
  // Wait until every API answer has reached the page and its handlers have run.
  const settled = async () => {
    for (let quiet = 0; quiet < 3; quiet = pending ? 0 : quiet + 1) await page.waitForTimeout(50);
  };
  return { page, context, errors, requests, settled };
}

function makeTag(text, word, id, labels, extra = {}) {
  const start = text.indexOf(word);
  return {
    id, state: 'confirmed', lineage: [], feedback: [],
    span: { start, end: start + word.length, text: word, sentence_text: text },
    concepts: labels.map(label => ({
      concept_text: word, folio_label: label, folio_iri: `https://example.org/${label.replace(/\W/g, '')}`,
      confidence: 0.9, branches: ['Event'], state: 'confirmed',
    })),
    ...extra,
  };
}

function makeJob(id, text, result = {}, extra = {}) {
  return {
    id, status: 'completed', input: { content: text, format: 'plain_text', ontology: 'folio' },
    result: {
      ontology_id: 'folio', canonical_text: { full_text: text }, annotations: [], individuals: [],
      properties: [], propositions: [], triples: [], metadata: {}, ...result,
    },
    ...extra,
  };
}

function run(scenarios) {
  const { chromium } = require(modulePath);
  (async () => {
    const browser = await chromium.launch();
    try {
      await scenarios[scenarioName](browser);
    } finally {
      await browser.close();
    }
  })().catch(error => {
    console.error(error);
    process.exit(1);
  });
}

module.exports = { ORIGIN, openApp, makeJob, makeTag, run };
