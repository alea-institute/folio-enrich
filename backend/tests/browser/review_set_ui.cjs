// Real frontend and baked fixtures with local request stubs. Backend persistence
// and export are covered separately through the FastAPI routes.
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const [modulePath, frontend, scenario, screenshot] = process.argv.slice(2);
const { chromium } = require(modulePath);
const read = file => fs.readFileSync(path.join(frontend, file), 'utf8');
const fixture = JSON.parse(read('review_sets/synthetic_force_claim.json'));
const base = 'http://folio-enrich.test';
const origin = '/enrich/' + fixture.cache.job.id;

async function openFixture(browser) {
  const page = await browser.newPage();
  const errors = [];
  const writes = [];
  page.on('pageerror', error => errors.push(error.message));
  const job = structuredClone(fixture.cache.job);
  job.review_set = fixture.title;
  await page.route('**/*', route => {
    const url = new URL(route.request().url());
    const json = body => route.fulfill({ json: body });
    if (url.origin !== base) return route.fulfill({ status: 404, body: '' });
    if (url.pathname === '/') return route.fulfill({ contentType: 'text/html', body: read('index.html') });
    if (url.pathname === '/review-sets') return json([{ job_id: job.id, title: job.review_set }]);
    if (url.pathname === origin) return json(job);
    if (url.pathname.startsWith(origin + '/annotations/')) {
      const [, id, action] = url.pathname.slice(origin.length).split('/').filter(Boolean);
      const annotation = job.result.annotations.find(item => item.id === id);
      assert.ok(annotation, 'Unknown annotation: ' + id);
      if (action === 'lineage') {
        assert.equal(route.request().method(), 'GET');
        return json({
          annotation_id: id,
          lineage: annotation.lineage ?? [],
          sentence_text: annotation.span.sentence_text ?? null,
        });
      }
      assert.equal(route.request().method(), 'POST');
      assert.ok(['confirm', 'reject', 'promote'].includes(action), 'Unexpected annotation action: ' + action);
      writes.push([id, action]);
      if (action === 'promote') {
        const index = route.request().postDataJSON().concept_index;
        [annotation.concepts[0], annotation.concepts[index]] = [annotation.concepts[index], annotation.concepts[0]];
        annotation.concepts[0].state = 'confirmed';
        annotation.concepts[index].state = 'backup';
      }
      annotation.state = action === 'reject' ? 'rejected' : 'confirmed';
      annotation.reviewer_verdict = { promote: 'swapped', confirm: 'confirmed', reject: 'rejected' }[action];
      return json({ annotation });
    }
    if (url.pathname === '/static/demos/rich_motion.json') return json(JSON.parse(read('demos/rich_motion.json')));
    if (url.pathname === '/settings') return json({ llm_provider: 'google', llm_model: 'test', proposition_taxonomy: {} });
    if (url.pathname === '/settings/providers') return json({ providers: {}, current: {} });
    if (url.pathname === '/settings/known-models') return json({ models: {} });
    if (url.pathname === '/concepts/batch') return json({});
    return route.fulfill({ status: 404, json: {} });
  });
  return { page, errors, writes, job };
}

async function reviewSet(page, writes) {
  await page.goto(base + '/');
  await page.getByRole('heading', { name: 'Review sets' }).waitFor();
  const reviewSetLink = page.getByRole('link', { name: fixture.title });
  await reviewSetLink.and(page.locator('.sample-btn')).click();
  const queue = page.getByRole('region', { name: 'Review queue' });
  const selection = queue.locator('#reviewQueueSelection');
  const classSpan = page.locator('[data-ann-id="force"]').first();
  const propSpan = page.locator('[data-ann-id="force"] [data-prop-id="claim-property"]');
  const tooltip = page.locator('#tooltip');
  await classSpan.waitFor();
  await page.locator('label.toggle:has(#hideUncertainToggle) .toggle-track').click();
  assert.equal(await page.locator('#hideUncertainToggle').isChecked(), false);
  await classSpan.waitFor({ state: 'visible' });
  await propSpan.click();
  await tooltip.getByText('Claims', { exact: true }).waitFor();
  await selection.getByText('Claims', { exact: true }).waitFor();
  await selection.getByText('Property', { exact: true }).waitFor();
  await propSpan.and(page.locator('.review-queue-tag')).waitFor();
  assert.equal(await queue.locator('details').count(), 0);
  await page.locator('[data-ind-id="vale"]').click();
  await selection.getByText('Individual', { exact: true }).waitFor();
  assert.equal(await selection.locator('strong').textContent(), 'Officer Vale');

  const lineage = page.waitForResponse(response => new URL(response.url()).pathname === origin + '/annotations/force/lineage');
  await classSpan.click();
  assert.equal((await lineage).status(), 200);
  await tooltip.getByText('Excessive Force Claim', { exact: true }).waitFor();
  await selection.locator('strong').filter({ hasText: 'Excessive Force Claim' }).waitFor();
  await selection.getByText('Class', { exact: true }).waitFor();
  await tooltip.getByText('Alternatives', { exact: true }).click();
  await tooltip.getByText('Captures the rights violation at a broader level.', { exact: true }).waitFor();
  await tooltip.getByText('Sources · Model A', { exact: true }).waitFor();
  await tooltip.getByText('Describes the alleged conduct without naming the claim.', { exact: true }).waitFor();
  await tooltip.getByText('Sources · Model B', { exact: true }).waitFor();
  if (screenshot) await page.screenshot({ path: screenshot });
  await tooltip.getByRole('button', { name: 'Swap to Civil Rights Claim' }).click();
  await page.locator('[data-ann-id="force"][data-label="Civil Rights Claim"]').first().waitFor();
  assert.deepEqual(writes, [['force', 'promote']]);
  await page.reload();
  await page.locator('[data-ann-id="force"][data-label="Civil Rights Claim"]').first().waitFor();
  assert.equal(new URL(page.url()).searchParams.get('job'), fixture.cache.job.id);

  // Put the clicked tag beyond the visible queue, as in a long document.
  const witnessTag = page.locator('[data-ann-id="witness"]');
  await witnessTag.evaluate(tag => {
    tag.closest('#annotatedText').style.marginTop = '120vh';
  });
  await witnessTag.scrollIntoViewIfNeeded();
  const queueHeading = queue.getByRole('heading', { name: 'Review queue' });
  const headingInView = () => queueHeading.evaluate(el => {
    const { top, bottom } = el.getBoundingClientRect();
    const panel = el.closest('.panel-body').getBoundingClientRect();
    return top >= Math.max(0, panel.top) && bottom <= Math.min(innerHeight, panel.bottom);
  });
  assert.equal(await headingInView(), false);
  await witnessTag.click();
  await selection.locator('strong').filter({ hasText: 'Witness' }).waitFor();
  await witnessTag.and(page.locator('.review-queue-tag')).waitFor();
  assert.equal(await headingInView(), true);
}

async function legacyDemo(page) {
  await page.goto(base + '/?demo=rich_motion');
  const tags = page.locator('.annotation-span');
  await tags.first().waitFor();
  assert.ok(await page.locator('.property-span').count());
  assert.ok(await page.locator('.individual-span').count());
  await tags.first().click();
  await page.locator('#tooltip.visible').waitFor();
  assert.equal(await page.locator('#tooltip [data-review-tag]').count(), 0);
  assert.equal(new URL(page.url()).searchParams.get('demo'), 'rich_motion');
  if (screenshot) await page.screenshot({ path: screenshot });
}

async function tabTo(page, selector, key = 'Tab') {
  for (let step = 0; step < 180; step++) {
    if (await page.locator(':focus').evaluateAll((elements, sel) => elements.some(el => el.matches(sel)), selector)) {
      return;
    }
    await page.keyboard.press(key);
  }
  assert.fail('Keyboard could not reach ' + selector);
}

async function keyboardReview(page, writes) {
  await page.goto(base + '/?job=' + fixture.cache.job.id);
  const queue = page.getByRole('region', { name: 'Review queue' });
  const selection = queue.locator('#reviewQueueSelection strong');
  const progress = queue.getByRole('status');
  const selected = label => selection.filter({ hasText: label }).waitFor();
  const reviewed = count => progress.filter({ hasText: count + ' of 4 reviewed' }).waitFor();
  const press = async (selector, direction) => {
    await tabTo(page, selector, direction);
    await page.keyboard.press('Enter');
  };

  await reviewed(0);
  assert.equal(await queue.locator('progress').getAttribute('value'), '0');
  await selected('Excessive Force Claim');
  await press('#reviewNext');
  await selected('Documentary Evidence');
  await press('#reviewPrevious', 'Shift+Tab');
  await selected('Excessive Force Claim');

  const firstReason = queue.getByText('Captures the rights violation at a broader level.', { exact: true });
  await firstReason.waitFor();
  await queue.getByText('Sources · Model A', { exact: true }).waitFor();
  await queue.getByText('Describes the alleged conduct without naming the claim.', { exact: true }).waitFor();
  await queue.getByText('Sources · Model B', { exact: true }).waitFor();
  await press('#reviewQueueCurrent summary');
  await firstReason.waitFor({ state: 'hidden' });
  await press('#reviewQueueCurrent summary');
  await firstReason.waitFor();
  await press('#reviewQueueCurrent [data-review-index="1"]');
  await reviewed(1);
  await selected('Documentary Evidence');
  assert.equal(await queue.locator('details').count(), 0);
  assert.equal(await page.locator('#reviewQueueSelection').evaluate(el => el === document.activeElement), true);
  await press('#reviewQueueCurrent [data-review-action="reject"]');
  await reviewed(2);
  await selected('Complaint');
  await press('#reviewQueueCurrent [data-review-action="confirm"]');
  await reviewed(3);
  await selected('Witness');
  await press('#reviewQueueCurrent [data-review-action="confirm"]');
  await reviewed(4);
  assert.equal(await queue.locator('progress').getAttribute('value'), '4');
  assert.deepEqual(writes, [['force', 'promote'], ['log', 'reject'], ['complaint', 'confirm'], ['witness', 'confirm']]);
  await tabTo(page, '#reviewExportLink', 'Shift+Tab');
  assert.equal(await queue.getByRole('link', { name: 'Export verdicts' }).getAttribute('href'), base + origin + '/review-export');
  if (screenshot) await page.screenshot({ path: screenshot });
}

(async () => {
  let browser;
  try { browser = await chromium.launch(); } catch (error) { console.error(error.message); process.exit(3); }
  try {
    const { page, errors, writes } = await openFixture(browser);
    await ({ reviewSet, legacyDemo, keyboardReview }[scenario])(page, writes);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
