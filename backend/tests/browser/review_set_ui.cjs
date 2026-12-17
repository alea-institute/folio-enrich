// Real frontend and baked fixtures with local request stubs. Backend persistence
// and export are covered separately through the FastAPI routes.
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const [modulePath, frontend, selectedScenario, screenshot] = process.argv.slice(2);
const read = file => fs.readFileSync(path.join(frontend, file), 'utf8');
const fixture = JSON.parse(fs.readFileSync(path.join(__dirname, '../fixtures/review_sets/synthetic_force_claim.json'), 'utf8'));
const base = 'http://folio-enrich.test';
const origin = '/enrich/' + fixture.cache.job.id;

const oddTagId = `force,"reviewer's tag"`;
const inertMarkup = '<b data-import-probe>Imported text</b>';
const lineageAction = 'review" data-lineage-probe="';
const sameLabelScenarios = ['sameLabelConflict', 'missingSwapConflict', 'ambiguousSwapConflict', 'iriLessSwapConflict'];
const swapIri = 'https://example.org/review/police-misconduct';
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

function expectation(annotation, layer = 'annotations') {
  const primary = layer === 'annotations' ? annotation.concepts[0]
    : layer === 'properties' ? annotation : annotation.class_links[0];
  const { folio_iri = null, folio_label = null } = primary;
  const concept_text = primary.concept_text ?? annotation.property_text ?? annotation.mention_text;
  return {
    review_revision: annotation.review_revision ?? 0,
    expected_primary: { folio_iri, folio_label, concept_text },
  };
}

async function openFixture(browser, scenario) {
  const page = await browser.newPage();
  const errors = [];
  const writes = [];
  page.on('pageerror', error => errors.push(error.message));
  const job = structuredClone(fixture.cache.job);
  if (!['insightsLineage', 'ordinaryJob', 'legacyDemo'].includes(scenario)) {
    job.review_set = fixture.title;
    job.review_capability = {
      is_review_set: true,
      enabled: scenario !== 'reviewDisabled',
      can_write: !['reviewDisabled', 'reviewReadOnly'].includes(scenario),
    };
  }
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
  if (scenario === 'iriLessSwapConflict') force.concepts[2].folio_iri = null;
  let releaseCatalog;
  const catalogGate = new Promise(resolve => { releaseCatalog = resolve; });
  let writeRefused = false;
  let madeStale = false;
  await page.route('**/*', async route => {
    const url = new URL(route.request().url());
    const json = body => route.fulfill({ json: body });
    if (url.origin !== base) return route.fulfill({ status: 404, body: '' });
    if (url.pathname === '/') return route.fulfill({ contentType: 'text/html', body: read('index.html') });
    if (url.pathname === '/review-sets') {
      if (scenario === 'catalogFailed') return route.abort('failed');
      if (scenario === 'catalogPending') await catalogGate;
      if (!job.review_set || !job.review_capability.enabled) return route.fulfill({ status: 404, json: { detail: 'Not Found' } });
      return json([{ job_id: job.id, title: job.review_set }]);
    }
    if (url.pathname === origin) return json(job);
    if (url.pathname === '/feedback/insights/' + job.id) return json(insights);
    if (/^\/(properties|individuals)\//.test(url.pathname.slice(origin.length))) {
      assert.equal(route.request().method(), 'POST');
      const [layer, id, action] = url.pathname.slice(origin.length + 1).split('/');
      const tag = job.result[layer].find(item => item.id === id);
      assert.ok(tag);
      const { concept_index: index, ...precondition } = route.request().postDataJSON();
      assert.deepEqual(precondition, expectation(tag, layer));
      assert.ok(['swap', 'confirm', 'reject', 'restore'].includes(action));
      if (action === 'swap') {
        assert.equal(index, 1);
        const [alternate] = tag.alternates;
        const { folio_label, folio_iri } = layer === 'properties' ? tag : tag.class_links[0];
        tag.alternates[0] = { folio_label, folio_iri };
        if (layer === 'properties') Object.assign(tag, alternate);
        else tag.class_links[0] = { folio_label: alternate.folio_label, folio_iri: alternate.folio_iri };
      }
      tag.review_revision = (tag.review_revision ?? 0) + 1;
      tag.reviewer_verdict = { swap: 'swapped', confirm: 'confirmed', reject: 'rejected', restore: 'unreviewed' }[action];
      if (action === 'restore') delete tag.state;
      else tag.state = action === 'reject' ? 'rejected' : 'confirmed';
      writes.push([id, action]);
      return json({ annotation: tag });
    }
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
      if (!job.review_set) {
        assert.equal(action, 'reject');
        assert.equal(route.request().postData(), null);
        writes.push([id, action]);
        return json({ status: 'rejected', annotation_id: id, same_concept_count: 0 });
      }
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
        if (scenario === 'sameLabelConflict') {
          [annotation.concepts[1], annotation.concepts[2]] = [annotation.concepts[2], annotation.concepts[1]];
        }
        if (scenario === 'missingSwapConflict') annotation.concepts.splice(1);
        if (scenario === 'ambiguousSwapConflict') annotation.concepts[1].folio_iri = annotation.concepts[2].folio_iri;
        if (scenario === 'iriLessSwapConflict') annotation.concepts[2].concept_text = 'Different holding';
        return route.fulfill({ status: 409, json: { detail: 'This tag changed. Review the current tag and try again.' } });
      }
      assert.deepEqual(precondition, expectation(annotation));
      writes.push([id, action]);
      if (action === 'promote') {
        assert.ok(index > 0 && index < annotation.concepts.length);
        if (scenario === 'sameLabelConflict') {
          assert.equal(index, 1);
          assert.equal(annotation.concepts[index].folio_iri, swapIri);
        }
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
  return { page, errors, writes, job, releaseCatalog };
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
  assert.equal(await queue.locator('details').evaluate(details => details.open), true);
  await queue.getByText('Captures the asserting relation.', { exact: true }).waitFor();
  await page.locator('[data-ind-id="vale"]').click();
  await selection.getByText('Individual', { exact: true }).waitFor();
  assert.equal(await selection.locator('strong').textContent(), 'Police Officer');
  await selection.getByText('Officer Vale', { exact: true }).waitFor();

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
  const response = await catalog;
  assert.equal(response.status(), 404);
  assert.deepEqual(await response.json(), { detail: 'Not Found' });
  const tag = page.locator('[data-ann-id="complaint"]').first();
  await tag.waitFor();
  assert.equal(await page.getByRole('heading', { name: 'Review sets' }).count(), 0);
  assert.equal(await page.getByRole('region', { name: 'Review queue' }).count(), 0);
  await tag.click();
  const tooltip = page.locator('#tooltip.visible');
  await tooltip.getByText('Review sets are turned off').waitFor();
  assert.equal(await tooltip.locator('[data-review-action], [data-remove-tag], .tooltip-feedback-btn').count(), 0);
  assert.equal(await page.locator('#postJobReviewToggle').isDisabled(), true);
  await legacyDemo(page);
  assert.equal(await page.getByRole('region', { name: 'Review queue' }).count(), 0);
}

async function ordinaryJob(page, writes) {
  await page.goto(base + '/?job=' + fixture.cache.job.id);
  await page.locator('[data-ann-id="complaint"]').first().click();
  await page.locator('#tooltip').getByRole('button', { name: 'Remove tag', exact: true }).click();
  const sent = page.waitForRequest(request => new URL(request.url()).pathname === origin + '/annotations/complaint/reject');
  const saved = page.waitForResponse(response => new URL(response.url()).pathname === origin + '/annotations/complaint/reject');
  await page.locator('#tooltip .tag-remove-confirm').getByRole('button', { name: 'Remove', exact: true }).click();
  const request = await sent;
  assert.equal(request.method(), 'POST');
  assert.equal(request.postData(), null);
  assert.equal((await saved).status(), 200);
  assert.deepEqual(writes, [['complaint', 'reject']]);
}

async function directJobWithoutCatalog(page, writes, _scenario, releaseCatalog) {
  try {
    await page.goto(base + '/?job=' + fixture.cache.job.id, { waitUntil: 'domcontentloaded' });
    const queue = page.getByRole('region', { name: 'Review queue' });
    await queue.getByRole('button', { name: 'Confirm', exact: true }).click();
    await queue.getByRole('status').filter({ hasText: '1 of 6 reviewed' }).waitFor();
    assert.deepEqual(writes, [['force', 'confirm']]);
  } finally {
    releaseCatalog();
  }
}

async function reviewReadOnly(page, writes) {
  await page.goto(base + '/?job=' + fixture.cache.job.id);
  const queue = page.getByRole('region', { name: 'Review queue' });
  await queue.getByRole('alert').getByText(/Annotation access is required/).waitFor();
  assert.equal(await queue.locator('[data-review-action]').count(), 0);
  await queue.getByText('Alternatives', { exact: true }).waitFor();
  assert.equal(await page.locator('#postJobReviewToggle').isDisabled(), true);
  assert.deepEqual(writes, []);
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

  await progress.filter({ hasText: '0 of 6 reviewed' }).waitFor();
  await tabTo(page, '#reviewLayerFilter');
  await page.keyboard.press('ArrowDown');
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

async function keyboardLayerReview(page, writes) {
  await page.goto(base + '/?job=' + fixture.cache.job.id);
  const queue = page.getByRole('region', { name: 'Review queue' });
  const filter = queue.getByRole('combobox', { name: 'Tag layer' });
  const selection = queue.locator('#reviewQueueSelection');
  const status = count => queue.getByRole('status').filter({ hasText: count }).waitFor();
  const selected = label => selection.locator('strong').filter({ hasText: label }).waitFor();
  const press = async selector => {
    await tabTo(page, selector);
    await page.keyboard.press('Enter');
  };
  await status('0 of 6 reviewed');
  assert.deepEqual(await filter.locator('option').allTextContents(), [
    'All (6)', 'Class (4)', 'Property (1)', 'Individual (1)',
  ]);
  await selected('Excessive Force Claim');
  for (const label of ['Claims', 'Police Officer', 'Documentary Evidence', 'Complaint', 'Witness']) {
    await press('#reviewNext');
    await selected(label);
  }

  await tabTo(page, '#reviewLayerFilter');
  await page.keyboard.press('End');
  await page.keyboard.press('ArrowUp');
  assert.equal(await filter.inputValue(), 'properties');
  await status('0 of 1 reviewed');
  await selected('Claims');
  await selection.getByText('Property', { exact: true }).waitFor();
  await queue.getByText('Expressed as a claim.', { exact: true }).waitFor();
  await queue.getByText('Captures the asserting relation.', { exact: true }).waitFor();
  await queue.getByText('Sources · Model B', { exact: true }).waitFor();
  await press('#reviewQueueCurrent button[data-review-index="1"]');
  await status('1 of 1 reviewed');
  await selected('Asserted');
  await queue.getByRole('button', { name: 'Swap to Claims', exact: true }).waitFor();
  await page.locator('[data-ann-id="force"][data-label="Excessive Force Claim"] [data-prop-id="claim-property"]').waitFor();

  await tabTo(page, '#reviewLayerFilter');
  await page.keyboard.press('End');
  assert.equal(await filter.inputValue(), 'individuals');
  await status('0 of 1 reviewed');
  await selected('Police Officer');
  await selection.getByText('Individual', { exact: true }).waitFor();
  await press('#reviewQueueCurrent [data-review-action="reject"]');
  await status('1 of 1 reviewed');
  await selection.getByText('Rejected', { exact: true }).waitFor();
  await press('#reviewQueueCurrent [data-review-action="restore"]');
  await status('0 of 1 reviewed');
  await press('#reviewQueueCurrent [data-review-action="confirm"]');
  await status('1 of 1 reviewed');
  await selection.getByText('Confirmed', { exact: true }).waitFor();
  assert.deepEqual(writes, [
    ['claim-property', 'swap'], ['vale', 'reject'], ['vale', 'restore'], ['vale', 'confirm'],
  ]);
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
  await queue.getByRole('status').filter({ hasText: '1 of 6 reviewed' }).waitFor();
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
  await queue.getByRole('status').filter({ hasText: '1 of 7 reviewed' }).waitFor();
  assert.deepEqual(writes, [['overlap', 'promote']]);
}

async function sameLabelConflict(page, writes, scenario) {
  await page.goto(base + '/?job=' + fixture.cache.job.id);
  const queue = page.getByRole('region', { name: 'Review queue' });
  const swaps = queue.getByRole('button', { name: 'Swap to Holding', exact: true });
  await swaps.nth(1).focus();
  assert.equal(await swaps.count(), 2);
  await page.keyboard.press('Enter');
  await queue.getByRole('alert').getByText(/This tag changed/).waitFor();
  assert.deepEqual(writes, []);
  if (scenario === 'sameLabelConflict') {
    assert.equal(await swaps.nth(0).evaluate(button => document.activeElement === button), true);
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

const scenarios = {
  reviewSet, legacyDemo, reviewDisabled, ordinaryJob, keyboardReview, keyboardLayerReview, importedStrings, reviewConflict,
  popoverConflict, sameLabelConflict, missingSwapConflict: sameLabelConflict,
  ambiguousSwapConflict: sameLabelConflict, iriLessSwapConflict: sameLabelConflict,
  reviewAccess, reviewReadOnly, insightsLineage,
  catalogFailed: directJobWithoutCatalog, catalogPending: directJobWithoutCatalog,
};

function checkLayerQueueSetup(html, job) {
  const nodes = new Map();
  const rendered = vm.createContext({
    currentJob: job,
    currentJobId: job.id,
    accumulatedAnnotations: job.result.annotations,
    accumulatedProperties: job.result.properties,
    accumulatedIndividuals: job.result.individuals,
    isReviewSet: () => true,
    canWriteCurrentJob: () => true,
    setReviewQueueNotice: () => {},
    _hideTooltip: () => {},
    escapeHtml: String,
    escapeAttr: String,
    API: base,
    document: {
      querySelectorAll: () => [],
      getElementById(id) {
        if (!nodes.has(id)) nodes.set(id, {
          addEventListener(_event, handler) { this.change = handler; },
          focus: () => {},
          querySelector: () => null,
        });
        return nodes.get(id);
      },
    },
  });
  const code = html.slice(html.indexOf('function reviewConceptLabel('), html.indexOf('function showReviewTagPopover('));
  vm.runInContext(code + '\nrenderReviewQueue();', rendered);
  const filter = nodes.get('reviewLayerFilter');
  assert.equal(filter.innerHTML, '<option value="all">All (6)</option><option value="annotations">Class (4)</option>'
    + '<option value="properties">Property (1)</option><option value="individuals">Individual (1)</option>');
  const host = nodes.get('reviewQueueCurrent');
  const selectNext = () => vm.runInContext('stepReviewQueue(1)', rendered);
  for (const label of ['Excessive Force Claim', 'Claims', 'Police Officer', 'Documentary Evidence', 'Complaint', 'Witness']) {
    assert.ok(host.innerHTML.includes('chip-label">' + label + '</strong>'), label);
    selectNext();
  }
  filter.change({ target: { value: 'properties' } });
  assert.match(host.innerHTML, /<details open>/);
  assert.match(host.innerHTML, /Captures the asserting relation/);
  assert.match(host.innerHTML, /Sources · Model B/);
  assert.match(host.innerHTML, /aria-label="Swap to Asserted"/);
  const expected = vm.runInContext('reviewPrecondition(accumulatedProperties[0], "properties")', rendered);
  assert.deepEqual(structuredClone(expected), expectation(job.result.properties[0], 'properties'));
  filter.change({ target: { value: 'individuals' } });
  assert.match(host.innerHTML, /Police Officer/);
  assert.equal(nodes.get('reviewQueueProgress').textContent, '0 of 1 reviewed');
}

async function checkSetups() {
  for (const scenario of Object.keys(scenarios)) {
    let handler;
    const page = {
      on: (event, listener) => {
        assert.equal(event, 'pageerror');
        assert.equal(typeof listener, 'function');
      },
      route: (pattern, intercept) => {
        assert.equal(pattern, '**/*');
        handler = intercept;
      },
    };
    const { job, writes, releaseCatalog } = await openFixture({ newPage: async () => page }, scenario);
    const request = (pathname, method = 'GET', body = null) => handler({
      request: () => ({
        url: () => base + pathname,
        method: () => method,
        postData: () => body === null ? null : JSON.stringify(body),
        postDataJSON: () => body,
      }),
      fulfill: response => structuredClone(response),
      abort: error => ({ error }),
    });

    const { body: html } = await request('/');
    assert.match(html, /function tryLoadJob\(/);
    const catalog = request('/review-sets');
    assert.deepEqual((await request(origin)).json, job);
    releaseCatalog();
    const discovery = await catalog;
    if (scenario === 'catalogFailed') assert.equal(discovery.error, 'failed');
    else if (!job.review_capability?.enabled) assert.equal(discovery.status, 404);
    else assert.equal(discovery.json[0].job_id, job.id);

    if (['legacyDemo', 'reviewDisabled'].includes(scenario)) {
      assert.ok((await request('/static/demos/rich_motion.json')).json.cache.job);
    }
    if (scenario === 'ordinaryJob') {
      await request(origin + '/annotations/complaint/reject', 'POST');
      assert.deepEqual(writes, [['complaint', 'reject']]);
    }
    if (scenario === 'importedStrings') {
      assert.equal(job.result.metadata.activity_log[0].msg, inertMarkup);
      assert.equal(job.result.individuals[0].class_links[0].annotation_id, oddTagId);
    }
    if (scenario === 'insightsLineage') {
      assert.equal((await request('/feedback/insights/' + job.id)).json.recent_feedback[0].lineage[1].action, lineageAction);
    }
    if (scenario === 'keyboardLayerReview') {
      checkLayerQueueSetup(html, job);
      const [property] = job.result.properties;
      const [individual] = job.result.individuals;
      const propertyRoute = origin + '/properties/' + property.id;
      const individualRoute = origin + '/individuals/' + individual.id;
      const swapped = await request(propertyRoute + '/swap', 'POST', {
        ...expectation(property, 'properties'), concept_index: 1,
      });
      assert.equal(swapped.json.annotation.folio_label, 'Asserted');
      for (const action of ['reject', 'restore', 'confirm']) {
        const saved = await request(individualRoute + '/' + action, 'POST', expectation(individual, 'individuals'));
        assert.equal(saved.json.annotation.review_revision, individual.review_revision);
      }
      assert.deepEqual(writes, [
        ['claim-property', 'swap'], ['vale', 'reject'], ['vale', 'restore'], ['vale', 'confirm'],
      ]);
    }
    if (job.review_capability?.can_write) {
      const id = scenario === 'importedStrings' ? oddTagId : scenario === 'popoverConflict' ? 'overlap' : 'force';
      const route = origin + '/annotations/' + encodeURIComponent(id) + '/';
      const tag = job.result.annotations.find(annotation => annotation.id === id);
      assert.equal((await request(route + 'lineage')).json.annotation_id, id);
      const displayed = expectation(tag);
      if (['reviewConflict', 'popoverConflict', ...sameLabelScenarios].includes(scenario)) {
        const index = sameLabelScenarios.includes(scenario) ? 2 : 1;
        const stale = await request(route + 'promote', 'POST', { ...displayed, concept_index: index });
        assert.equal(stale.status, 409);
        assert.equal(tag.review_revision, 1);
        if (scenario === 'sameLabelConflict') {
          const retry = await request(route + 'promote', 'POST', { ...expectation(tag), concept_index: 1 });
          assert.equal(retry.json.annotation.concepts[0].folio_iri, swapIri);
        }
      } else {
        const saved = await request(route + 'confirm', 'POST', displayed);
        if (scenario === 'reviewAccess') assert.equal(saved.status, 403);
        else assert.equal(saved.json.annotation.reviewer_verdict, 'confirmed');
      }
    }
    process.stdout.write(`PASS ${scenario} setup\n`);
  }
}

(async () => {
  if (modulePath === '--setup-only') {
    await checkSetups();
    return;
  }
  const { chromium } = require(modulePath);
  let browser;
  try { browser = await chromium.launch(); } catch (error) { console.error(error.message); process.exit(3); }
  try {
    const { page, errors, writes, releaseCatalog } = await openFixture(browser, selectedScenario);
    await scenarios[selectedScenario](page, writes, selectedScenario, releaseCatalog);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
