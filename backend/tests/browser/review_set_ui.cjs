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

const oddTagId = `force,"reviewer's tag"`;
const inertMarkup = '<b data-import-probe>Imported text</b>';
const lineageAction = 'review" data-lineage-probe="';
const sameLabelScenarios = ['sameLabelConflict', 'missingSwapConflict', 'ambiguousSwapConflict'];
const insights = {
  total_feedback: 1, thumbs_up: 1, thumbs_down: 0,
  recent_feedback: [{
    rating: 'up', annotation_text: 'Excessive force',
    lineage: [
      { stage: 'reconciliation', action: 'confirmed' },
      { stage: 'resolution', action: lineageAction },
    ],
  }],
};

function expectation(annotation) {
  const { folio_iri = null, folio_label = null, concept_text } = annotation.concepts[0];
  return {
    review_revision: annotation.review_revision ?? 0,
    expected_primary: { folio_iri, folio_label, concept_text },
  };
}

async function openFixture(browser) {
  const page = await browser.newPage();
  const errors = [];
  const writes = [];
  page.on('pageerror', error => errors.push(error.message));
  const job = structuredClone(fixture.cache.job);
  if (scenario !== 'insightsLineage') job.review_set = fixture.title;
  const force = job.result.annotations.find(tag => tag.id === 'force');
  if (scenario === 'importedStrings') {
    force.id = oddTagId;
    const person = job.result.individuals[0];
    person.class_links[0].annotation_id = oddTagId;
    person.url = 'javascript:void(0)';
    job.result.metadata ??= {};
    job.result.metadata.activity_log = [{ stage: inertMarkup, msg: inertMarkup }];
    const overlapping = structuredClone(force);
    overlapping.id = 'overlap';
    overlapping.concepts[0].folio_label = 'Overlapping tag';
    job.result.annotations.push(overlapping);
  }
  if (['reviewConflict', 'popoverConflict'].includes(scenario)) force.concepts[1].folio_iri = null;
  if (scenario === 'popoverConflict') {
    const overlapping = structuredClone(force);
    overlapping.id = 'overlap';
    overlapping.span.start -= 3;
    overlapping.span.text = job.result.canonical_text.full_text.slice(overlapping.span.start, overlapping.span.end);
    overlapping.concepts[0].folio_label = 'Overlapping tag';
    job.result.annotations.push(overlapping);
  }
  if (sameLabelScenarios.includes(scenario)) {
    force.concepts[1].folio_label = force.concepts[2].folio_label = 'Holding';
  }
  let writeRefused = false;
  let madeStale = false;
  await page.route('**/*', route => {
    const url = new URL(route.request().url());
    const json = body => route.fulfill({ json: body });
    if (url.origin !== base) return route.fulfill({ status: 404, body: '' });
    if (url.pathname === '/') return route.fulfill({ contentType: 'text/html', body: read('index.html') });
    if (url.pathname === '/review-sets') {
      const enabled = scenario !== 'reviewDisabled';
      return route.fulfill({
        json: enabled ? [{ job_id: job.id, title: job.review_set }] : [],
        headers: { 'X-Review-Sets-Enabled': String(enabled) },
      });
    }
    if (url.pathname === origin) return json(job);
    if (url.pathname === '/feedback/insights/' + job.id) return json(insights);
    if (url.pathname.startsWith(origin + '/annotations/')) {
      const [, encodedId, action] = url.pathname.slice(origin.length).split('/').filter(Boolean);
      const id = decodeURIComponent(encodedId);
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
      const payload = route.request().postDataJSON();
      const { concept_index: index, ...precondition } = payload ?? {};
      if (scenario === 'reviewAccess' && !writeRefused) {
        writeRefused = true;
        return route.fulfill({ status: 403, json: { detail: 'Valid X-Annotation-Token required' } });
      }
      if (['reviewConflict', 'popoverConflict'].includes(scenario) && !madeStale) {
        assert.equal(id, scenario === 'popoverConflict' ? 'overlap' : 'force');
        assert.equal(action, 'promote');
        assert.equal(index, 1);
        assert.deepEqual(precondition, expectation(annotation));
        madeStale = true;
        [annotation.concepts[0], annotation.concepts[2]] = [annotation.concepts[2], annotation.concepts[0]];
        annotation.review_revision = 1;
        annotation.reviewer_verdict = 'swapped';
        return route.fulfill({ status: 409, json: { detail: 'This tag changed. Review the current tag and try again.' } });
      }
      if (sameLabelScenarios.includes(scenario) && !madeStale) {
        assert.equal(id, 'force');
        assert.equal(action, 'promote');
        assert.equal(index, 2);
        assert.deepEqual(precondition, expectation(annotation));
        madeStale = true;
        annotation.review_revision = 1;
        annotation.reviewer_verdict = 'confirmed';
        if (scenario === 'missingSwapConflict') annotation.concepts.splice(1);
        if (scenario === 'ambiguousSwapConflict') annotation.concepts[1].folio_iri = annotation.concepts[2].folio_iri;
        return route.fulfill({ status: 409, json: { detail: 'This tag changed. Review the current tag and try again.' } });
      }
      assert.deepEqual(precondition, expectation(annotation));
      writes.push([id, action]);
      if (action === 'promote') {
        assert.ok(index > 0 && index < annotation.concepts.length);
        [annotation.concepts[0], annotation.concepts[index]] = [annotation.concepts[index], annotation.concepts[0]];
        annotation.concepts[0].state = 'confirmed';
        annotation.concepts[index].state = 'backup';
      }
      annotation.state = action === 'reject' ? 'rejected' : 'confirmed';
      annotation.reviewer_verdict = { promote: 'swapped', confirm: 'confirmed', reject: 'rejected' }[action];
      annotation.review_revision = (annotation.review_revision ?? 0) + 1;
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

async function reviewDisabled(page) {
  const catalog = page.waitForResponse(response => new URL(response.url()).pathname === '/review-sets');
  await page.goto(base + '/?job=' + fixture.cache.job.id);
  assert.deepEqual(await (await catalog).json(), []);
  const tag = page.locator('[data-ann-id="complaint"]').first();
  await tag.waitFor();
  assert.equal(await page.getByRole('heading', { name: 'Review sets' }).count(), 0);
  assert.equal(await page.getByRole('region', { name: 'Review queue' }).count(), 0);
  await tag.click();
  await page.locator('#tooltip.visible').waitFor();
  assert.equal(await page.locator('#tooltip [data-review-tag]').count(), 0);
  await legacyDemo(page);
  assert.equal(await page.getByRole('region', { name: 'Review queue' }).count(), 0);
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

async function importedStrings(page, writes) {
  await page.goto(base + '/?job=' + fixture.cache.job.id);
  const text = page.locator('#annotatedText');
  const queue = page.getByRole('region', { name: 'Review queue' });
  const tooltip = page.locator('#tooltip');
  await text.locator('.annotation-span').first().waitFor();
  assert.equal(await page.locator('[data-import-probe]').count(), 0);
  assert.equal(await page.locator('.activity-stage').textContent(), inertMarkup);
  assert.equal(await page.locator('.activity-msg').textContent(), inertMarkup);

  const person = text.locator('[data-ind-id="vale"]');
  await person.click();
  await tooltip.getByText('Police Officer', { exact: true }).waitFor();
  assert.equal(await tooltip.locator('[onclick]').count(), 0);
  assert.equal(await tooltip.getByRole('link', { name: 'View source' }).count(), 0);
  await tooltip.getByText('Police Officer', { exact: true }).click();
  await queue.locator('strong').filter({ hasText: 'Excessive Force Claim' }).waitFor();
  const picker = tooltip.getByRole('combobox', { name: 'Class tag' });
  await picker.selectOption('overlap');
  await queue.locator('strong').filter({ hasText: 'Overlapping tag' }).waitFor();
  await picker.selectOption(oddTagId);
  await queue.locator('strong').filter({ hasText: 'Excessive Force Claim' }).waitFor();
  await text.locator('.review-queue-tag').first().waitFor();
  const confirm = tooltip.getByRole('button', { name: 'Confirm' });
  await confirm.focus();
  await page.keyboard.press('Enter');
  await page.waitForFunction(id => document.activeElement?.dataset.annId === id, oddTagId);
  assert.deepEqual(writes, [[oddTagId, 'confirm']]);
}

async function reviewConflict(page, writes) {
  await page.goto(base + '/?job=' + fixture.cache.job.id);
  const queue = page.getByRole('region', { name: 'Review queue' });
  const swap = queue.getByRole('button', { name: 'Swap to Civil Rights Claim' });
  await swap.focus();
  await page.keyboard.press('Enter');
  await queue.getByRole('alert').getByText(/This tag changed/).waitFor();
  await queue.locator('strong').filter({ hasText: 'Police Misconduct' }).waitFor();
  assert.equal(await queue.locator('details').evaluate(details => details.open), true);
  assert.equal(await swap.evaluate(button => document.activeElement === button), true);
  assert.deepEqual(writes, []);
  await page.keyboard.press('Enter');
  await queue.getByRole('status').filter({ hasText: '1 of 4 reviewed' }).waitFor();
  assert.deepEqual(writes, [['force', 'promote']]);
}

async function popoverConflict(page, writes) {
  await page.goto(base + '/?job=' + fixture.cache.job.id);
  const sharedSpan = page.locator('[data-ann-id="overlap"][data-multi-count="2"]').first();
  const tooltip = page.locator('#tooltip.visible');
  const picker = tooltip.getByRole('combobox', { name: 'Class tag' });
  const queue = page.getByRole('region', { name: 'Review queue' });
  await sharedSpan.focus();
  await page.keyboard.press('Enter');
  await picker.selectOption('force');
  await picker.selectOption('overlap');
  await queue.locator('details').evaluate(details => { details.open = false; });
  await tooltip.locator('summary').focus();
  await page.keyboard.press('Enter');
  const swap = tooltip.getByRole('button', { name: 'Swap to Civil Rights Claim' });
  await swap.focus();
  await page.keyboard.press('Enter');
  await queue.getByRole('alert').getByText(/This tag changed/).waitFor();
  assert.equal(await picker.inputValue(), 'overlap');
  assert.equal(await tooltip.locator('details').evaluate(details => details.open), true);
  assert.equal(await queue.locator('details').evaluate(details => details.open), false);
  assert.equal(await swap.evaluate(button => document.activeElement === button), true);
  await queue.locator('#reviewQueueSelection strong').filter({ hasText: 'Police Misconduct' }).waitFor();
  assert.deepEqual(writes, []);
  await page.keyboard.press('Enter');
  await queue.getByRole('status').filter({ hasText: '1 of 5 reviewed' }).waitFor();
  assert.deepEqual(writes, [['overlap', 'promote']]);
}

async function sameLabelConflict(page, writes) {
  await page.goto(base + '/?job=' + fixture.cache.job.id);
  const queue = page.getByRole('region', { name: 'Review queue' });
  const swaps = queue.getByRole('button', { name: 'Swap to Holding', exact: true });
  await swaps.nth(1).focus();
  assert.equal(await swaps.count(), 2);
  await page.keyboard.press('Enter');
  await queue.getByRole('alert').getByText(/This tag changed/).waitFor();
  assert.deepEqual(writes, []);
  if (scenario === 'sameLabelConflict') {
    assert.equal(await swaps.nth(1).evaluate(button => document.activeElement === button), true);
    await page.keyboard.press('Enter');
    await page.locator('[data-ann-id="force"][data-iri="https://example.org/review/police-misconduct"]').first().waitFor();
    assert.deepEqual(writes, [['force', 'promote']]);
  } else {
    const summary = queue.locator('summary');
    assert.equal(await summary.evaluate(el => document.activeElement === el), true);
    const details = queue.locator('details');
    const wasOpen = await details.evaluate(el => el.open);
    await page.keyboard.press('Enter');
    assert.equal(await details.evaluate(el => el.open), !wasOpen);
    assert.deepEqual(writes, []);
  }
}

async function insightsLineage(page) {
  await page.goto(base + '/?job=' + fixture.cache.job.id);
  await page.getByRole('tab', { name: 'Insights' }).click();
  const actions = page.locator('#insightsPanel .lineage-action');
  await actions.nth(1).waitFor();
  assert.equal(await actions.first().getAttribute('class'), 'lineage-action act-confirmed');
  assert.equal(await actions.nth(1).textContent(), 'Review" Data-Lineage-Probe="');
  assert.equal(await page.locator('#insightsPanel [data-lineage-probe]').count(), 0);
}

async function reviewAccess(page, writes) {
  await page.goto(base + '/?job=' + fixture.cache.job.id);
  const queue = page.getByRole('region', { name: 'Review queue' });
  await queue.getByRole('button', { name: 'Confirm', exact: true }).click();
  await queue.getByRole('alert').getByText(/Annotation access is required/).waitFor();
  assert.deepEqual(writes, []);
  await queue.getByRole('button', { name: 'Annotation access', exact: true }).click();
  await page.locator('#propositionAnnotationTokenInput:focus').waitFor();
}

(async () => {
  let browser;
  try { browser = await chromium.launch(); } catch (error) { console.error(error.message); process.exit(3); }
  try {
    const { page, errors, writes } = await openFixture(browser);
    await ({
      reviewSet, legacyDemo, reviewDisabled, keyboardReview, importedStrings, reviewConflict,
      popoverConflict, sameLabelConflict, missingSwapConflict: sameLabelConflict,
      ambiguousSwapConflict: sameLabelConflict, reviewAccess, insightsLineage,
    }[scenario])(page, writes);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
