// Real frontend and baked fixtures with local request stubs. Backend persistence
// and export are covered separately through the FastAPI routes.
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const readline = require('node:readline');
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
const rapidLayers = {
  rapidClassSwapReject: ['annotations', 'force', 'Civil Rights Claim'],
  rapidPropertySwapReject: ['properties', 'claim-property', 'Asserted'],
  rapidIndividualSwapReject: ['individuals', 'vale', 'Public Official'],
};
const exportLayers = {
  classExportTiming: ['annotations', 'force', 'Excessive Force Claim', 403],
  propertyExportTiming: ['properties', 'claim-property', 'Claims', 500],
  individualExportTiming: ['individuals', 'vale', 'Police Officer', 500],
};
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

function candidateAt(tag, layer, index = 0) {
  return layer === 'annotations' ? tag.concepts[index]
    : index > 0 ? tag.alternates[index - 1]
    : layer === 'properties' ? tag : tag.review_no_primary_class ? null : tag.class_links[0];
}

function targetId(tag, layer, index = 1) {
  return candidateAt(tag, layer, index)?.candidate_id ?? tag.review_null_candidate_ids?.[index];
}

function expectation(annotation, layer = 'annotations') {
  const primary = candidateAt(annotation, layer);
  return {
    layer,
    review_revision: annotation.review_revision ?? 0,
    expected_primary: {
      candidate_id: targetId(annotation, layer, 0),
      folio_iri: primary?.folio_iri ?? null,
      folio_label: primary?.folio_label ?? null,
      concept_text: primary?.concept_text ?? annotation.property_text ?? annotation.mention_text,
      ...(layer === 'individuals' ? { annotation_id: primary?.annotation_id ?? null } : {}),
    },
  };
}

function assignFixtureIds(job) {
  for (const layer of ['annotations', 'properties', 'individuals']) {
    for (const tag of job.result[layer]) {
      const count = layer === 'annotations' ? tag.concepts.length : 1 + (tag.alternates?.length ?? 0);
      for (let index = 0; index < count; index++) {
        const identity = `${layer}-${tag.id}-${index}`;
        const candidate = candidateAt(tag, layer, index);
        if (candidate) candidate.candidate_id = identity;
        else (tag.review_null_candidate_ids ??= {})[index] = identity;
      }
    }
  }
}

async function openFixture(browser, scenario) {
  const page = await browser.newPage();
  const errors = [];
  const writes = [];
  page.on('pageerror', error => errors.push(error.message));
  const job = structuredClone(fixture.cache.job);
  if (!['insightsLineage', 'ordinaryJob', 'ordinaryIndividualFallback', 'legacyDemo'].includes(scenario)) {
    job.review_set = fixture.title;
    job.review_capability = {
      is_review_set: true,
      enabled: scenario !== 'reviewDisabled',
      can_write: !['reviewDisabled', 'reviewReadOnly', 'reviewReimport'].includes(scenario),
    };
  }
  if (scenario === 'reviewReimport') job.reimport_required = true;
  const force = job.result.annotations.find(tag => tag.id === 'force');
  if (scenario === 'layerIdentityAndRendering') {
    const [property] = job.result.properties;
    property.id = force.id;
    property.alternates[0].folio_label = 'constructor';
    const [individual] = job.result.individuals;
    individual.class_links.push({
      folio_iri: 'https://example.org/review/secondary', folio_label: 'Secondary class', confidence: 0.99,
    });
    individual.alternates[0].confidence = 0.1;
  }
  if (scenario === 'unlinkedIndividual') job.result.individuals[0].class_links = [];
  if (scenario === 'feedbackSnapshots') {
    const [individual] = job.result.individuals;
    Object.assign(individual.class_links[0], {
      annotation_id: force.id, folio_iri: force.concepts[0].folio_iri, folio_label: force.concepts[0].folio_label,
    });
  }
  if (scenario === 'detailNavigation') {
    const [individual] = job.result.individuals;
    individual.individual_type = 'named_entity';
    individual.class_links[0].annotation_id = force.id;
  }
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
  if (scenario === 'sameCandidateIdentity') {
    force.concepts[1] = { ...force.concepts[0], reason: 'Different evidence, same class' };
  }
  if (['overlappingLayerVerdicts', 'propertyCardPicker'].includes(scenario)) {
    const [individual] = job.result.individuals;
    const [property] = job.result.properties;
    job.result.individuals.push({ ...structuredClone(individual), id: 'other-vale', name: 'Second Vale' });
    job.result.properties.push({ ...structuredClone(property), id: 'other-property', folio_label: 'Alleges' });
    const otherClass = { ...structuredClone(force), id: 'other-force', reviewer_verdict: 'confirmed' };
    otherClass.concepts[0].folio_label = 'Different class';
    job.result.annotations.push(otherClass);
  }
  if (scenario === 'ordinaryIndividualFallback') {
    force.concepts[0].folio_definition = 'Baked class definition';
    force.concepts[0].folio_alt_labels = ['Baked class alias'];
    const link = job.result.individuals[0].class_links[0];
    Object.assign(link, { annotation_id: force.id, folio_iri: force.concepts[0].folio_iri,
      folio_label: 'Individual link label', folio_definition: 'Link definition' });
  }
  if (job.review_set && !job.reimport_required) assignFixtureIds(job);
  if (['feedbackSnapshots', 'sameCandidateIdentity'].includes(scenario)) {
    force.feedback = [{ rating: 'up', comment: 'Initial note', review_primary: expectation(force).expected_primary }];
  }
  let releaseCatalog;
  const catalogGate = new Promise(resolve => { releaseCatalog = resolve; });
  let writeRefused = false;
  let madeStale = false;
  let hold;
  const holdNextWrite = (pathname, status) => {
    assert.equal(hold, undefined);
    let started, release;
    const entered = new Promise(resolve => { started = resolve; });
    const gate = new Promise(resolve => { release = resolve; });
    hold = { pathname, status, started, gate };
    return { entered, release };
  };
  const conflict = route => route.fulfill({ status: 409, json: { detail: 'This tag changed. Review the current tag and try again.' } });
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
    if (hold?.pathname === url.pathname && route.request().method() === 'POST') {
      const { started, gate, status } = hold;
      hold = undefined;
      started();
      await gate;
      if (status) return route.fulfill({ status, json: {} });
    }
    if (url.pathname === '/feedback/insights/' + job.id) return json(insights);
    if (url.pathname === origin + '/feedback') {
      assert.equal(scenario, 'feedbackSnapshots');
      assert.equal(route.request().method(), 'POST');
      const { annotation_id, rating, comment, note_only, ...expected } = route.request().postDataJSON();
      assert.equal(annotation_id, 'force');
      if (note_only) {
        assert.deepEqual(expected, { layer: 'annotations', expected_primary: expectation(force).expected_primary });
        assert.equal(force.feedback[0].rating, rating);
        await new Promise(resolve => setTimeout(resolve, 100));
        force.feedback[0].comment = comment;
        writes.push([annotation_id, 'note', comment]);
        return route.fulfill({ status: 201, json: { annotation: force } });
      }
      if (rating === 'down') {
        assert.deepEqual(expected, expectation(force));
        force.review_revision = (force.review_revision ?? 0) + 1;
        force.feedback = [{ rating: 'up', comment: 'Updated elsewhere', review_primary: expected.expected_primary }];
        return route.fulfill({ status: 409, json: { detail: 'This tag changed. Review the current tag and try again.' } });
      }
      assert.deepEqual(expected, expectation(force));
      force.review_revision = (force.review_revision ?? 0) + 1;
      force.feedback = [{ rating, comment, review_primary: expected.expected_primary, review_revision: expected.review_revision }];
      writes.push([annotation_id, 'feedback', expected.review_revision, comment]);
      return route.fulfill({ status: 201, json: { annotation: force } });
    }
    if (/^\/(properties|individuals)\//.test(url.pathname.slice(origin.length))) {
      assert.equal(route.request().method(), 'POST');
      const [layer, id, action] = url.pathname.slice(origin.length + 1).split('/');
      const tag = job.result[layer].find(item => item.id === id);
      assert.ok(tag);
      const { candidate_id: target, ...precondition } = route.request().postDataJSON();
      if (precondition.review_revision !== (tag.review_revision ?? 0)
          || precondition.expected_primary?.candidate_id !== targetId(tag, layer, 0)) {
        return conflict(route);
      }
      assert.deepEqual(precondition, expectation(tag, layer));
      assert.ok(['swap', 'confirm', 'reject', 'restore'].includes(action));
      if (action === 'swap') {
        assert.equal(target, targetId(tag, layer));
        const [alternate] = tag.alternates;
        if (layer === 'properties') {
          const { folio_label, folio_iri, candidate_id } = tag;
          tag.alternates[0] = { folio_label, folio_iri, candidate_id };
          Object.assign(tag, alternate);
        } else {
          tag.alternates[0] = tag.class_links[0] ?? null;
          tag.class_links.splice(0, Number(tag.class_links.length > 0), ...(alternate ? [alternate] : []));
          const nullIds = tag.review_null_candidate_ids ?? {};
          const [oldNull, newNull] = [nullIds[0], nullIds[1]];
          delete nullIds[0];
          delete nullIds[1];
          if (oldNull) nullIds[1] = oldNull;
          if (newNull) nullIds[0] = newNull;
          tag.review_null_candidate_ids = nullIds;
        }
      }
      tag.review_revision = (tag.review_revision ?? 0) + 1;
      tag.reviewer_verdict = { swap: 'swapped', confirm: 'confirmed', reject: 'rejected', restore: 'unreviewed' }[action];
      if (action === 'restore') delete tag.state;
      else tag.state = action === 'reject' ? 'rejected' : 'confirmed';
      writes.push(scenario === 'layerIdentityAndRendering' ? [layer, id, action] : [id, action]);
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
      assert.ok(['confirm', 'reject', 'restore', 'swap'].includes(action), 'Unexpected annotation action: ' + action);
      if (!job.review_set) {
        assert.equal(action, 'reject');
        assert.equal(route.request().postData(), null);
        writes.push([id, action]);
        return json({ status: 'rejected', annotation_id: id, same_concept_count: 0 });
      }
      const payload = route.request().postDataJSON();
      const { candidate_id: target, ...precondition } = payload ?? {};
      const index = annotation.concepts.findIndex(candidate => candidate.candidate_id === target);
      if (scenario === 'reviewAccess' && !writeRefused) {
        writeRefused = true;
        return route.fulfill({ status: 403, json: { detail: 'Valid X-Annotation-Token required' } });
      }
      if (['reviewConflict', 'popoverConflict'].includes(scenario) && !madeStale) {
        assert.equal(id, scenario === 'popoverConflict' ? 'overlap' : 'force');
        assert.equal(action, 'swap');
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
        assert.equal(action, 'swap');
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
      if (precondition.review_revision !== (annotation.review_revision ?? 0)
          || precondition.expected_primary?.candidate_id !== annotation.concepts[0].candidate_id) {
        return conflict(route);
      }
      assert.deepEqual(precondition, expectation(annotation));
      if (scenario === 'sameCandidateIdentity' && action === 'swap') {
        await new Promise(resolve => setTimeout(resolve, 100));
      }
      writes.push(scenario === 'feedbackSnapshots' ? [id, action, precondition.review_revision] : [id, action]);
      if (action === 'swap') {
        assert.ok(index > 0 && index < annotation.concepts.length);
        if (scenario === 'sameLabelConflict') {
          assert.equal(index, 1);
          assert.equal(annotation.concepts[index].folio_iri, swapIri);
        }
        [annotation.concepts[0], annotation.concepts[index]] = [annotation.concepts[index], annotation.concepts[0]];
      }
      annotation.state = action === 'reject' ? 'rejected' : 'confirmed';
      annotation.reviewer_verdict = { swap: 'swapped', confirm: 'confirmed', reject: 'rejected', restore: 'unreviewed' }[action];
      annotation.review_revision = (annotation.review_revision ?? 0) + 1;
      return json({ annotation });
    }
    if (url.pathname === '/static/demos/rich_motion.json') return json(JSON.parse(read('demos/rich_motion.json')));
    if (scenario === 'staleOrdinaryControls' && /^\/enrich\/[^/]+\/annotations\/[^/]+\/reject$/.test(url.pathname)) {
      const demo = JSON.parse(read('demos/rich_motion.json')).cache;
      const annotation = demo.job.result.annotations[0];
      assert.equal(url.pathname, `/enrich/${demo.jobId}/annotations/${annotation.id}/reject`);
      writes.push([annotation.id, 'reject']);
      return json({ same_concept_count: 1, folio_iri: annotation.concepts[0].folio_iri });
    }
    if (url.pathname === '/settings') return json({ llm_provider: 'google', llm_model: 'test', proposition_taxonomy: {} });
    if (url.pathname === '/settings/providers') return json({ providers: {}, current: {} });
    if (url.pathname === '/settings/known-models') return json({ models: {} });
    const detailNavigationBatch = scenario === 'detailNavigation' && url.pathname === '/concepts/batch';
    if (detailNavigationBatch || (url.pathname === '/concepts/_'
        && ['layerIdentityAndRendering', 'feedbackSnapshots', 'detailNavigation'].includes(scenario))) {
      const candidates = [
        ...job.result.annotations.flatMap(tag => tag.concepts),
        ...job.result.individuals[0].class_links, ...job.result.individuals[0].alternates,
      ];
      const detailForIri = iri => {
        const candidate = candidates.find(value => value?.folio_iri === iri);
        if (!candidate) return null;
        const { folio_label: label } = candidate;
        return {
          iri, label, definition: 'Detail for ' + label,
          ...(scenario === 'detailNavigation' ? { hierarchy_path: [
            { iri_hash: 'root', label: 'Root' }, { iri_hash: iri.split('/').pop(), iri, label },
          ] } : {}),
        };
      };
      if (detailNavigationBatch) {
        assert.equal(route.request().method(), 'POST');
        const { iri_hashes: iris } = route.request().postDataJSON();
        return json(Object.fromEntries(iris.map(iri => [iri, detailForIri(iri)]).filter(([, detail]) => detail)));
      }
      const detail = detailForIri(url.searchParams.get('iri'));
      if (detail) return json(detail);
    }
    if (url.pathname === '/concepts/batch') return json({});
    return route.fulfill({ status: 404, json: {} });
  });
  return { page, errors, writes, job, releaseCatalog, holdNextWrite };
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
  await page.locator('#annotatedText [data-ind-id="vale"]').click();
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
  assert.equal(await tooltip.locator('[data-review-action]').count(), 0);
  await queue.getByRole('button', { name: 'Swap to Civil Rights Claim' }).click();
  await page.locator('[data-ann-id="force"][data-label="Civil Rights Claim"]').first().waitFor();
  assert.deepEqual(writes, [['force', 'swap']]);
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
  await press('#reviewQueueCurrent [data-review-candidate-id="annotations-force-1"]');
  await reviewed(1);
  await selected('Civil Rights Claim');
  assert.equal(await page.locator('#reviewQueueSelection').evaluate(el => el === document.activeElement), true);
  await press('#reviewNext');
  await selected('Documentary Evidence');
  assert.equal(await queue.locator('details').count(), 0);
  await press('#reviewQueueCurrent [data-review-action="reject"]');
  await reviewed(2);
  await selected('Documentary Evidence');
  await press('#reviewNext');
  await selected('Complaint');
  await press('#reviewQueueCurrent [data-review-action="confirm"]');
  await reviewed(3);
  await selected('Complaint');
  await press('#reviewNext');
  await selected('Witness');
  await press('#reviewQueueCurrent [data-review-action="confirm"]');
  await reviewed(4);
  assert.equal(await queue.locator('progress').getAttribute('value'), '4');
  assert.deepEqual(writes, [['force', 'swap'], ['log', 'reject'], ['complaint', 'confirm'], ['witness', 'confirm']]);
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
  await press('#reviewQueueCurrent button[data-review-candidate-id="properties-claim-property-1"]');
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
  assert.equal(await tooltip.getByRole('button', { name: 'Confirm' }).count(), 0);
  const confirm = queue.getByRole('button', { name: 'Confirm' });
  await confirm.focus();
  await page.keyboard.press('Enter');
  await queue.locator('#reviewQueueSelection:focus').getByText('Confirmed', { exact: true }).waitFor();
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
  await queue.getByRole('link', { name: 'Export verdicts', exact: true }).waitFor();
  assert.equal(await queue.getByRole('alert').count(), 0);
  assert.deepEqual(writes, [['force', 'swap']]);
}

async function popoverConflict(page, writes) {
  const attempts = [];
  page.on('request', request => {
    if (request.method() === 'POST' && request.url().startsWith(base + origin + '/')) {
      attempts.push(new URL(request.url()).pathname.slice(origin.length));
    }
  });
  await page.goto(base + '/?job=' + fixture.cache.job.id);
  const sharedSpan = page.locator('#annotatedText [data-ann-id="overlap"][data-multi-count="2"]')
    .filter({ hasNot: page.locator('.property-span') });
  const tooltip = page.locator('#tooltip.visible');
  const picker = tooltip.getByRole('combobox', { name: 'Class tag' });
  const queue = page.getByRole('region', { name: 'Review queue' });
  const force = queue.locator('[data-review-layer="annotations"][data-review-tag="force"]');
  const overlap = queue.locator('[data-review-layer="annotations"][data-review-tag="overlap"]');

  await sharedSpan.click();
  await picker.selectOption('force');
  await force.waitFor();
  await tooltip.getByRole('button', { name: 'Close', exact: true }).click();

  await sharedSpan.focus();
  await page.keyboard.press('Enter');
  await page.keyboard.press('Tab');
  assert.equal(await picker.evaluate(el => el === document.activeElement), true);
  await page.keyboard.press('End');
  await force.waitFor();
  await page.keyboard.press('Home');
  await overlap.waitFor();
  assert.deepEqual(attempts, []);
  await queue.locator('details').evaluate(details => { details.open = false; });
  await tooltip.locator('summary').focus();
  await page.keyboard.press('Enter');
  assert.equal(await tooltip.getByRole('button', { name: 'Swap to Civil Rights Claim' }).count(), 0);
  assert.equal(await picker.inputValue(), 'overlap');
  assert.equal(await tooltip.locator('details').evaluate(details => details.open), true);
  assert.equal(await queue.locator('details').evaluate(details => details.open), false);
  await queue.locator('summary').evaluate(summary => { summary.parentElement.open = true; });
  const swap = overlap.getByRole('button', { name: 'Swap to Civil Rights Claim' });
  await swap.focus();
  await page.keyboard.press('Enter');
  await queue.getByRole('alert').getByText(/This tag changed:.*\(overlap\)\. Current concept: Police Misconduct/).waitFor();
  assert.equal(await picker.inputValue(), 'overlap');
  assert.equal(await tooltip.locator('details').evaluate(details => details.open), true);
  assert.equal(await swap.evaluate(button => document.activeElement === button), true);
  await queue.locator('#reviewQueueSelection strong').filter({ hasText: 'Police Misconduct' }).waitFor();
  assert.deepEqual(attempts, ['/annotations/overlap/swap']);
  assert.deepEqual(writes, []);
  await page.keyboard.press('Enter');
  await queue.getByRole('status').filter({ hasText: '1 of 7 reviewed' }).waitFor();
  assert.deepEqual(attempts, ['/annotations/overlap/swap', '/annotations/overlap/swap']);
  assert.deepEqual(writes, [['overlap', 'swap']]);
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
    assert.deepEqual(writes, [['force', 'swap']]);
  } else if (scenario === 'missingSwapConflict') {
    const summary = queue.locator('summary');
    assert.equal(await summary.evaluate(el => document.activeElement === el), true);
    const details = queue.locator('details');
    const wasOpen = await details.evaluate(el => el.open);
    await page.keyboard.press('Enter');
    assert.equal(await details.evaluate(el => el.open), !wasOpen);
    assert.deepEqual(writes, []);
    const link = queue.locator('#reviewExportLink');
    await queue.getByRole('link', { name: 'Export verdicts · Unsaved decision', exact: true }).waitFor();
    assert.equal(await link.getAttribute('href'), null);
    await queue.getByRole('button', { name: 'Discard failed action' }).click();
    await queue.getByRole('link', { name: 'Export verdicts', exact: true }).waitFor();
    assert.equal(await link.getAttribute('href'), base + origin + '/review-export');
    assert.equal(await queue.getByRole('alert').count(), 0);
    assert.deepEqual(writes, []);
  } else {
    const target = swaps.nth(1);
    assert.equal(await target.evaluate(button => document.activeElement === button), true);
    assert.equal(await target.getAttribute('data-review-candidate-id'), 'annotations-force-2');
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

async function layerIdentityAndRendering(page, writes) {
  await page.goto(base + '/?job=' + fixture.cache.job.id);
  const queue = page.locator('#reviewQueue');
  const selection = queue.locator('#reviewQueueSelection');
  const property = page.locator('#annotatedText .property-span[data-prop-id="force"]');
  const person = page.locator('#annotatedText .individual-span[data-ind-id="vale"]');
  await property.click();
  await page.locator('#tooltip').getByText('Claims', { exact: true }).waitFor();
  await selection.getByText('Property', { exact: true }).waitFor();
  await property.and(page.locator('.review-queue-tag')).waitFor();
  assert.equal(await page.locator('#annotatedText .annotation-span[data-ann-id="force"].review-queue-tag').count(), 0);
  await queue.getByRole('button', { name: 'Confirm', exact: true }).click();
  await selection.getByText('Confirmed', { exact: true }).waitFor();
  await selection.getByText('Property', { exact: true }).waitFor();
  assert.deepEqual(writes, [['properties', 'force', 'confirm']]);
  await queue.getByRole('button', { name: 'Next tag' }).click();
  await selection.getByText('Individual', { exact: true }).waitFor();
  await queue.getByRole('button', { name: 'Next tag' }).click();
  await selection.getByText('Documentary Evidence', { exact: true }).waitFor();

  const filter = queue.getByRole('combobox', { name: 'Tag layer' });
  await filter.selectOption('properties');
  await queue.getByRole('button', { name: 'Swap to constructor' }).click();
  await selection.getByText('constructor', { exact: true }).waitFor();
  assert.equal(await page.locator('#propertiesList .prop-text').textContent(), 'constructor');
  await queue.getByRole('button', { name: 'Reject', exact: true }).click();
  await property.and(page.locator('[data-state="rejected"]')).waitFor();
  assert.match(await property.evaluate(el => getComputedStyle(el).textDecorationLine), /line-through/);

  await filter.selectOption('individuals');
  await queue.getByRole('button', { name: 'Swap to Public Official' }).click();
  await selection.getByText('Public Official', { exact: true }).waitFor();
  await person.click();
  await page.locator('#tooltip .multi-pill').first().getByText('Public Official', { exact: true }).waitFor();
  await page.locator('#detailInfo').getByText('Detail for Public Official', { exact: true }).waitFor();
  await queue.getByRole('button', { name: 'Reject', exact: true }).click();
  await person.and(page.locator('[data-state="rejected"]')).waitFor();
  assert.match(await person.evaluate(el => getComputedStyle(el).textDecorationLine), /line-through/);
}

async function unlinkedIndividual(page, writes) {
  await page.goto(base + '/?job=' + fixture.cache.job.id);
  const queue = page.locator('#reviewQueue');
  await queue.getByRole('combobox', { name: 'Tag layer' }).selectOption('individuals');
  const selection = queue.locator('#reviewQueueSelection');
  await selection.getByText('No class', { exact: true }).waitFor();
  await queue.getByRole('button', { name: 'Swap to Public Official' }).click();
  await selection.getByText('Public Official', { exact: true }).waitFor();
  await queue.getByRole('button', { name: 'Swap to No class' }).click();
  await selection.getByText('No class', { exact: true }).waitFor();
  assert.deepEqual(writes, [['vale', 'swap'], ['vale', 'swap']]);
}

async function feedbackSnapshots(page, writes, _scenario, _releaseCatalog, holdNextWrite) {
  await page.goto(base + '/?job=' + fixture.cache.job.id);
  const queue = page.locator('#reviewQueue');
  const notes = page.locator('#detailNotes');
  const link = queue.locator('#reviewExportLink');
  const alert = queue.getByRole('alert');
  const assertExport = async suffix => {
    const text = suffix ? `Export verdicts · ${suffix}` : 'Export verdicts';
    await queue.getByRole('link', { name: text, exact: true }).waitFor();
    assert.equal(await link.getAttribute('href'), suffix ? null : base + origin + '/review-export');
    assert.equal(await link.getAttribute('aria-disabled'), String(!!suffix));
  };
  const classSpan = page.locator('#annotatedText .annotation-span[data-ann-id="force"]').first();
  await classSpan.click();
  await assertExport();
  assert.equal(await alert.count(), 0);
  const down = notes.getByRole('button', { name: 'Thumbs down' });
  await down.focus();
  const rating = holdNextWrite(origin + '/feedback');
  try {
    await page.keyboard.press('Enter');
    await rating.entered;
    await assertExport('Saving…');
    assert.equal(await alert.count(), 0);
  } finally {
    rating.release();
  }
  await alert.getByText(/This tag changed/).waitFor();
  await notes.locator('[data-feedback-rating="down"]:focus').waitFor();
  await assertExport('Unsaved decision');

  await notes.locator('#detailFeedbackNote').fill('Queued note');
  await assertExport('Unsaved decision');
  await alert.getByText(/This tag changed/).waitFor();
  const note = holdNextWrite(origin + '/feedback');
  let confirm;
  try {
    await queue.getByRole('button', { name: 'Confirm', exact: true }).click();
    await note.entered;
    await assertExport('Saving…');
    await alert.getByText(/This tag changed/).waitFor();
    confirm = holdNextWrite(origin + '/annotations/force/confirm');
    note.release();
    await confirm.entered;
    await assertExport('Saving…');
    assert.equal(await alert.count(), 0);
  } finally {
    note.release();
    confirm?.release();
  }
  await queue.getByRole('status').filter({ hasText: '1 of 6 reviewed' }).waitFor();
  assert.equal(await alert.count(), 0);
  await assertExport();
  assert.deepEqual(writes, [['force', 'note', 'Queued note'], ['force', 'confirm', 1]]);
  assert.equal(await notes.locator('#detailFeedbackNote').inputValue(), 'Queued note');

  await classSpan.click();
  await assertExport();
  const swap = holdNextWrite(origin + '/annotations/force/swap');
  try {
    await queue.getByRole('button', { name: 'Swap to Civil Rights Claim' }).click();
    await swap.entered;
    await assertExport('Saving…');
  } finally {
    swap.release();
  }
  await classSpan.and(page.locator('[data-label="Civil Rights Claim"]')).waitFor();
  await assertExport();
  await notes.getByRole('button', { name: 'Thumbs up', pressed: false }).waitFor();
  assert.equal(await notes.locator('#detailFeedbackNote').inputValue(), '');
  await page.locator('#annotatedText .individual-span[data-ind-id="vale"]').click();
  await page.locator('#detailInfo').getByText('Detail for Excessive Force Claim', { exact: true }).waitFor();
  await assertExport();
  assert.equal(await alert.count(), 0);
  assert.equal(await notes.getByRole('button', { name: 'Thumbs up' }).count(), 0);
  assert.equal(await notes.locator('#detailFeedbackNote').count(), 0);
  assert.deepEqual(writes, [
    ['force', 'note', 'Queued note'], ['force', 'confirm', 1], ['force', 'swap', 2],
  ]);
}

async function sameCandidateIdentity(page, writes) {
  await page.goto(base + '/?job=' + fixture.cache.job.id);
  const queue = page.locator('#reviewQueue');
  const notes = page.locator('#detailNotes');
  await page.locator('#annotatedText .annotation-span[data-ann-id="force"]').first().click();
  await notes.getByRole('button', { name: 'Thumbs up', pressed: true }).waitFor();
  const swap = queue.getByRole('button', { name: 'Swap to Excessive Force Claim' });
  const reject = queue.getByRole('button', { name: 'Reject', exact: true });
  await swap.evaluate(button => {
    const reject = button.closest('[data-review-tag]').querySelector('[data-review-action="reject"]');
    button.click();
    reject.click();
  });
  await queue.getByRole('alert').getByText(/This tag changed/).waitFor();
  assert.deepEqual(writes, [['force', 'swap']]);
  await notes.getByRole('button', { name: 'Thumbs up', pressed: false }).waitFor();
  assert.equal(await notes.locator('#detailFeedbackNote').inputValue(), '');
  assert.equal(await reject.count(), 1);
}

async function overlappingLayerVerdicts(page, writes) {
  await page.goto(base + '/?job=' + fixture.cache.job.id);
  const queue = page.locator('#reviewQueue');
  const tooltip = page.locator('#tooltip');
  const property = page.locator('#annotatedText .property-span[data-prop-ids]').first();
  await property.click();
  let picker = tooltip.getByRole('combobox', { name: 'Property tag' });
  await picker.selectOption('other-property');
  await queue.locator('#reviewQueueSelection').getByText('Alleges').waitFor();
  await queue.getByRole('button', { name: 'Reject', exact: true }).click();
  await property.click();
  assert.match(await picker.locator('option[value="other-property"]').textContent(), /Alleges · Rejected/);
  assert.match(await picker.locator('option[value="claim-property"]').textContent(), /Claims · Unreviewed/);

  const person = page.locator('#annotatedText .individual-span[data-ind-id="vale"]').first();
  await person.click();
  const first = tooltip.locator('.multi-pill').filter({ hasText: 'Officer Vale' });
  const second = tooltip.locator('.multi-pill').filter({ hasText: 'Second Vale' });
  await second.click();
  await queue.locator('#reviewQueueSelection').getByText('Individual', { exact: true }).waitFor();
  await queue.getByRole('button', { name: 'Reject', exact: true }).click();
  await person.click();
  await first.getByText('Unreviewed', { exact: true }).waitFor();
  await second.getByText('Rejected', { exact: true }).waitFor();

  await page.locator('#annotatedText .annotation-span[data-ann-id="force"]').first().focus();
  await page.keyboard.press('Enter');
  picker = tooltip.getByRole('combobox', { name: 'Class tag' });
  assert.match(await picker.locator('option[value="other-force"]').textContent(), /Different class · Confirmed/);
  assert.deepEqual(writes, [['other-property', 'reject'], ['other-vale', 'reject']]);
}

async function ordinaryIndividualFallback(page, writes) {
  await page.goto(base + '/?job=' + fixture.cache.job.id);
  const person = page.locator('#annotatedText .individual-span[data-ind-id="vale"]');
  await person.click();
  const detail = page.locator('#detailInfo');
  await detail.getByText('Baked class definition', { exact: true }).waitFor();
  await detail.getByText('Baked class alias', { exact: true }).waitFor();
  assert.deepEqual(writes, []);
}

async function rapidSwapReject(page, writes, scenario) {
  const [layer, id, promoted] = rapidLayers[scenario];
  const attempts = [];
  page.on('request', request => {
    if (request.method() === 'POST' && request.url().startsWith(base + origin + '/')) {
      attempts.push(new URL(request.url()).pathname.slice(origin.length));
    }
  });
  await page.goto(base + '/?job=' + fixture.cache.job.id);
  const queue = page.locator('#reviewQueue');
  const card = queue.locator(`[data-review-layer="${layer}"][data-review-tag="${id}"]`);
  if (id !== 'force') await page.locator(`#annotatedText [data-${layer === 'properties' ? 'prop' : 'ind'}-id="${id}"]`).first().click();
  const swap = card.getByRole('button', { name: 'Swap to ' + promoted });
  await swap.evaluate((button, id) => {
    const card = button.closest('[data-review-tag]');
    const reject = card.querySelector('[data-review-action="reject"]');
    reject.focus();
    button.click();
    document.getElementById('reviewNext').click();
    document.getElementById('reviewPrevious').click();
    document.querySelector('#annotatedText [data-ann-id="complaint"]').click();
    assertSameTag();
    reject.click();
    function assertSameTag() {
      if (document.querySelector('#reviewQueueCurrent [data-review-tag]').dataset.reviewTag !== id) {
        throw new Error('Selection moved while a write was pending');
      }
    }
  }, id);
  const alert = await queue.getByRole('alert').getByText(/This tag changed/).textContent();
  assert.ok(alert.includes('(' + id + ')'));
  assert.ok(alert.includes('Current concept: ' + promoted));
  await card.waitFor();
  await queue.locator('#reviewQueueSelection:focus').getByText(promoted, { exact: true }).waitFor();
  assert.deepEqual(attempts, [`/${layer}/${id}/swap`, `/${layer}/${id}/reject`]);
  assert.deepEqual(writes, [[id, 'swap']]);
}

async function detailNavigation(page, writes) {
  await page.goto(base + '/?job=' + fixture.cache.job.id);
  const queue = page.locator('#reviewQueue');
  const hierarchy = page.locator('#detailAncestry');
  const selection = queue.locator('#reviewQueueSelection');
  const conceptLabel = selection.getByRole('group', { name: 'Concept label', exact: true }).locator('.chip-label');
  const excerpt = selection.getByRole('group', { name: 'Tagged text excerpt', exact: true });
  const forceSelected = async () => {
    await conceptLabel.filter({ hasText: /^Excessive Force Claim$/ }).waitFor();
    assert.equal(await excerpt.textContent(), 'Excessive Force Claim');
  };
  await page.locator('#annotatedText [data-ind-id="vale"]').first().click();
  await conceptLabel.filter({ hasText: /^Police Officer$/ }).waitFor();
  await hierarchy.getByRole('button', { name: /Alternatives/ }).click();
  const civilRights = hierarchy.getByText('Civil Rights Claim', { exact: true });
  await civilRights.waitFor();
  await queue.getByRole('button', { name: 'Next tag' }).click();
  await conceptLabel.filter({ hasText: /^Documentary Evidence$/ }).waitFor();
  await hierarchy.getByText('Police Officer', { exact: true }).click();
  await conceptLabel.filter({ hasText: /^Police Officer$/ }).waitFor();
  assert.equal(await hierarchy.locator('[data-hierarchy-promote], [data-hierarchy-candidate-id], .alt-promote-icon').count(), 0);
  await civilRights.click();
  await forceSelected();
  assert.equal(await page.locator('#detailContent button:visible').filter({ hasText: /^(Confirm|Reject|Restore|Swap|Promote|Remove tag|Remove all)/ }).count(), 0);
  await page.getByRole('tab', { name: 'Individuals' }).click();
  await page.locator('#individualsList [data-ind-id="vale"]').click();
  await conceptLabel.filter({ hasText: /^Police Officer$/ }).waitFor();
  await page.getByRole('tab', { name: 'Concepts' }).click();
  await page.locator('#conceptsList [data-annotation-target="force"]').getByText('Excessive Force Claim', { exact: true }).click();
  await forceSelected();
  assert.deepEqual(writes, []);
}

async function propertyCardPicker(page, writes) {
  await page.goto(base + '/?job=' + fixture.cache.job.id);
  await page.getByRole('tab', { name: 'Properties' }).click();
  await page.locator('#propertiesList [data-prop-id="claim-property"]').click();
  const picker = page.locator('#tooltip.visible').getByRole('combobox', { name: 'Property tag' });
  await picker.selectOption('other-property');
  await page.locator('#reviewQueueSelection').getByText('Alleges', { exact: true }).waitFor();
  assert.equal(await page.locator('#tooltip [data-review-action]').count(), 0);
  await page.locator('#reviewQueueHeading').click();
  assert.equal(await page.locator('#tooltip.visible').count(), 0);
  assert.deepEqual(writes, []);
}

async function reviewReimport(page, writes) {
  await page.goto(base + '/?job=' + fixture.cache.job.id);
  await page.locator('#reviewReimportNotice').filter({ hasText: /^Re-import this review set$/ }).waitFor();
  assert.equal(await page.locator('#reviewQueue [data-review-action]').count(), 0);
  await page.locator('#reviewExportLink').waitFor({ state: 'hidden' });
  await page.getByRole('tab', { name: 'Export', exact: true }).click();
  const tab = page.getByRole('tabpanel', { name: 'Export' });
  await tab.getByRole('status').filter({ hasText: /^Re-import this review set$/ }).waitFor();
  assert.equal(await tab.getByRole('button').count(), 0);
  assert.equal(await tab.getByRole('checkbox').count(), 0);
  assert.deepEqual(writes, []);
}

async function exportTiming(page, writes, scenario, _releaseCatalog, holdNextWrite) {
  const [layer, id, label, status] = exportLayers[scenario];
  const endpoint = `${origin}/${layer}/${id}/reject`;
  await page.goto(base + '/?job=' + fixture.cache.job.id);
  const queue = page.locator('#reviewQueue');
  const selection = queue.locator('#reviewQueueSelection');
  const selectedLabel = selection.locator('.chip-label');
  const next = queue.getByRole('button', { name: 'Next tag' });
  const link = queue.locator('#reviewExportLink');
  const reject = queue.getByRole('button', { name: 'Reject', exact: true });
  await selectedLabel.filter({ hasText: /^Excessive Force Claim$/ }).waitFor();
  for (let index = 0; index < Object.keys(exportLayers).indexOf(scenario); index++) await next.click();
  const chosen = selectedLabel.filter({ hasText: label });
  await chosen.waitFor();
  await queue.getByRole('button', { name: 'Confirm', exact: true }).click();
  await selection.getByText('Confirmed', { exact: true }).waitFor();
  await queue.getByRole('link', { name: 'Export verdicts', exact: true }).waitFor();
  assert.equal(new URL(await link.getAttribute('href')).pathname, origin + '/review-export');

  let held = holdNextWrite(endpoint, status);
  try {
    const synchronous = await reject.evaluate(button => {
      button.click();
      const link = document.getElementById('reviewExportLink');
      return [link.getAttribute('href'), link.textContent, link.getAttribute('aria-disabled')];
    });
    assert.deepEqual(synchronous, [null, 'Export verdicts · Saving…', 'true']);
    await held.entered;
    if (layer === 'annotations') await next.click();
    else if (layer === 'properties') await queue.getByRole('button', { name: 'Previous tag' }).click();
    else await page.locator('#annotatedText [data-ann-id="complaint"]').first().click();
    await chosen.waitFor();
  } finally {
    held.release();
  }
  await queue.getByRole('alert').filter({ hasText: status === 403 ? /Annotation access is required/ : 'Review update failed' }).waitFor();
  await link.filter({ hasText: /^Export verdicts · Unsaved decision$/ }).waitFor();
  assert.equal(await link.getAttribute('href'), null);
  assert.equal(await selection.evaluate(el => document.activeElement === el), true);
  await chosen.waitFor();
  assert.deepEqual(writes, [[id, 'confirm']]);

  if (layer === 'annotations') {
    await next.click();
    await selectedLabel.filter({ hasText: 'Claims' }).waitFor();
    await queue.getByRole('alert').filter({ hasText: /Annotation access is required/ }).waitFor();
    assert.equal(await link.getAttribute('href'), null);
  }
  if (layer === 'properties') {
    await queue.getByRole('button', { name: 'Discard failed action' }).click();
    await selection.getByText('Confirmed', { exact: true }).waitFor();
    assert.equal(await queue.getByRole('alert').count(), 0);
    assert.equal(await link.getAttribute('href'), base + origin + '/review-export');
  }
  held = holdNextWrite(endpoint);
  try {
    const submit = layer === 'properties' ? reject : queue.getByRole('button', { name: 'Retry save' });
    await submit.click();
    await held.entered;
    await next.click();
    await chosen.waitFor();
    assert.equal(await link.getAttribute('href'), null);
  } finally {
    held.release();
  }
  await queue.getByRole('link', { name: 'Export verdicts', exact: true }).waitFor();
  assert.equal(await queue.getByRole('alert').count(), 0);
  await page.waitForFunction(label => document.querySelector('#reviewQueueSelection .chip-label').textContent !== label, label);
  assert.deepEqual(writes, [[id, 'confirm'], [id, 'reject']]);
}

async function staleOrdinaryControls(page, writes) {
  const demo = JSON.parse(read('demos/rich_motion.json')).cache;
  const annotation = demo.job.result.annotations[0];
  const attempts = [];
  page.on('request', request => {
    if (request.method() === 'POST' && /\/(bulk-reject|cascade-promote)$/.test(request.url())) attempts.push(request.url());
  });
  await page.goto(base + '/?job=' + fixture.cache.job.id);
  const queue = page.getByRole('region', { name: 'Review queue' });
  await queue.waitFor();
  await page.evaluate(() => loadDemoExemplar('rich_motion'));
  await queue.waitFor({ state: 'hidden' });
  await page.evaluate(id => dismissAnnotation(id), annotation.id);
  const toast = page.locator('#undoToast');
  await toast.getByRole('button', { name: 'Remove all 2' }).click();
  const remove = toast.getByRole('button', { name: 'Remove', exact: true });
  await remove.evaluate(button => { window.staleRemove = button; });
  await page.goBack();
  await queue.waitFor();
  await toast.waitFor({ state: 'detached' });
  await page.evaluate(() => window.staleRemove.click());

  await page.goForward();
  await queue.waitFor({ state: 'hidden' });
  await page.evaluate(id => showCascadeModal([_annotationDataById[id]], 'old', 'new', 'Old', 'New'), annotation.id);
  const modal = page.locator('#cascadeModal.visible');
  await modal.getByRole('button', { name: 'Apply (1)', exact: true }).waitFor();
  await page.goBack();
  await queue.waitFor();
  await modal.waitFor({ state: 'hidden' });
  await page.evaluate(async () => {
    await applyCascadeSelections();
    await cascadePromote('old', 'new', [], currentJob);
    await bulkDismiss('old');
  });
  assert.deepEqual(attempts, []);
  assert.deepEqual(writes, [[annotation.id, 'reject']]);
}

async function unratedNoteDraft(page, writes) {
  await page.goto(base + '/?job=' + fixture.cache.job.id);
  await page.locator('#annotatedText [data-ann-id="force"]').first().click();
  const queue = page.locator('#reviewQueue');
  const note = page.locator('#detailFeedbackNote');
  const expectNote = async value => {
    await page.waitForFunction(value => {
      const note = document.getElementById('detailFeedbackNote');
      return note?.getClientRects().length > 0 && note.value === value;
    }, value);
  };
  await note.fill('Unsaved candidate note');
  await queue.getByRole('button', { name: 'Confirm', exact: true }).click();
  await queue.locator('#reviewQueueSelection').getByText('Confirmed', { exact: true }).waitFor();
  await expectNote('Unsaved candidate note');
  await queue.getByRole('button', { name: 'Swap to Civil Rights Claim' }).click();
  await queue.locator('#reviewQueueSelection').getByText('Civil Rights Claim', { exact: true }).waitFor();
  await expectNote('');
  await queue.getByRole('button', { name: 'Swap to Excessive Force Claim' }).click();
  await queue.locator('#reviewQueueSelection .chip-label').filter({ hasText: /^Excessive Force Claim$/ }).waitFor();
  await expectNote('Unsaved candidate note');
  assert.deepEqual(writes, [['force', 'confirm'], ['force', 'swap'], ['force', 'swap']]);
}

const scenarios = {
  reviewSet, legacyDemo, reviewDisabled, ordinaryJob, keyboardReview, keyboardLayerReview, importedStrings, reviewConflict,
  popoverConflict, sameLabelConflict, missingSwapConflict: sameLabelConflict,
  ambiguousSwapConflict: sameLabelConflict, iriLessSwapConflict: sameLabelConflict,
  reviewAccess, reviewReadOnly, insightsLineage,
  catalogFailed: directJobWithoutCatalog, catalogPending: directJobWithoutCatalog,
  layerIdentityAndRendering, unlinkedIndividual, feedbackSnapshots, sameCandidateIdentity,
  overlappingLayerVerdicts, ordinaryIndividualFallback,
  rapidClassSwapReject: rapidSwapReject, rapidPropertySwapReject: rapidSwapReject, rapidIndividualSwapReject: rapidSwapReject,
  detailNavigation, propertyCardPicker, reviewReimport, unratedNoteDraft,
  classExportTiming: exportTiming, propertyExportTiming: exportTiming, individualExportTiming: exportTiming,
  staleOrdinaryControls,
};

const section = (html, start, end) => {
  const offset = html.indexOf(start);
  const limit = html.indexOf(end, offset);
  assert.ok(offset >= 0 && limit > offset, start);
  return html.slice(offset, limit);
};

function queueSetup(html, job, extensions = {}) {
  const nodes = new Map();
  const rendered = vm.createContext({
    currentJob: job,
    currentJobId: job.id,
    accumulatedAnnotations: job.result.annotations,
    accumulatedProperties: job.result.properties,
    accumulatedIndividuals: job.result.individuals,
    isReviewSet: () => true,
    canWriteCurrentJob: () => job.review_capability.can_write,
    _hideTooltip: () => {},
    window: {},
    ...extensions,
    escapeHtml: String,
    escapeAttr: String,
    API: base,
    document: {
      querySelectorAll: () => [],
      getElementById(id) {
        if (!nodes.has(id)) nodes.set(id, {
          addEventListener(event, handler) { this[event] = handler; },
          focus() { rendered.document.activeElement = this; },
          contains(node) { return node === this; },
          classList: { contains: () => false, add() {}, remove() {} },
          querySelector: () => null,
          querySelectorAll: () => [],
          scrollIntoView() {},
          setAttribute(name, value) { this[name] = value; },
          removeAttribute(name) { delete this[name]; },
          closest() { return this; },
          getBoundingClientRect: () => ({ top: 0, bottom: 10 }),
        });
        return nodes.get(id);
      },
    },
  });
  const code = section(html, 'function primaryIndividualClass(', 'function showTooltip(');
  vm.runInContext(code + '\nrenderReviewQueue();', rendered);
  return { nodes, rendered };
}

function checkLayerQueueSetup(html, job, scenario) {
  const { nodes, rendered } = queueSetup(html, job);
  const filter = nodes.get('reviewLayerFilter');
  assert.equal(filter.innerHTML, '<option value="all">All (6)</option><option value="annotations">Class (4)</option>'
    + '<option value="properties">Property (1)</option><option value="individuals">Individual (1)</option>');
  const host = nodes.get('reviewQueueCurrent');
  if (scenario === 'layerIdentityAndRendering') {
    vm.runInContext('selectReviewQueueTag(null, accumulatedProperties[0], "properties", false)', rendered);
    assert.match(host.innerHTML, /chip-label">Claims/);
    assert.match(host.innerHTML, /data-review-tag="force" data-review-layer="properties"/);
    vm.runInContext('stepReviewQueue(1)', rendered);
    assert.match(host.innerHTML, /chip-label">Police Officer/);
    const propertiesCode = html.slice(html.indexOf('function renderPropertiesTab('), html.indexOf('let PROPOSITION_TYPES'));
    vm.runInContext(propertiesCode + `
      renderPropertiesTab([{ ...accumulatedProperties[0], folio_label: 'constructor' }]);
    `, rendered);
    assert.match(nodes.get('propertiesList').innerHTML, /prop-text">constructor/);
    return;
  }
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

function fetchFixture(request) {
  return async (url, { method, body } = {}) => {
    const reply = await request(new URL(url).pathname, method, body ? JSON.parse(body) : null);
    return { status: reply.status, ok: (reply.status ?? 200) < 400, json: async () => reply.json };
  };
}

function queueWriteSetup(html, job, fetch) {
  return queueSetup(html, structuredClone(job), {
    fetch,
    _currentDetailAnnId: null, _currentDetailIndividual: null, _currentDetailCandidateId: null,
    _feedbackCache: {}, _noteCache: {}, _dismissedCache: {},
    _seedFeedbackCaches() {}, _seedDismissedCache() {},
    _rerenderAnnotatedTextNow() {}, renderConceptsList() {},
    renderPropertiesTab() {}, renderIndividualsTab() {}, annotationSpanForId: () => null,
  });
}

async function checkExportSetup(html, job, request, scenario, { holdNextWrite, readExport }) {
  const [layer, id, label, status] = exportLayers[scenario];
  const { nodes, rendered } = queueWriteSetup(html, job, fetchFixture(request));
  const run = code => vm.runInContext(code, rendered);
  const path = `${origin}/${layer}/${id}/reject`;
  const link = nodes.get('reviewExportLink');
  const card = nodes.get('reviewQueueCurrent');
  for (const id of ['reviewQueue', 'reviewQueueMessage', 'reviewExportLink', 'reviewRetryWrite',
    'reviewDiscardWrite', 'reviewNext', 'reviewPrevious']) assert.ok(html.includes(`id="${id}"`), id);
  assert.match(card.innerHTML, /id="reviewQueueSelection"[^]*class="chip-label"[^]*data-review-action="reject"/);
  const escapeLabel = new RegExp('chip-label">' + label + '</strong>');
  Object.assign(rendered, { layer, id });
  run('setReviewQueueTag(layer, id)');
  await run('saveTagReview(currentJob.result[layer].find(tag => tag.id === id), "confirm", undefined, layer)');
  assert.match(card.innerHTML, /Confirmed/);
  const href = link.href;
  const startReject = () => run('saveTagReview(currentJob.result[layer].find(tag => tag.id === id), "reject", undefined, layer)');

  if (!readExport) {
    const hold = await holdNextWrite(path, status);
    const failed = startReject();
    assert.equal(link.href, undefined);
    assert.equal(link.textContent, 'Export verdicts · Saving…');
    await hold.entered;
    run(layer === 'annotations' ? 'stepReviewQueue(1)' : layer === 'properties' ? 'stepReviewQueue(-1)'
      : 'selectReviewQueueTag(null, accumulatedAnnotations.find(tag => tag.id === "complaint"), "annotations", false)');
    assert.match(card.innerHTML, escapeLabel);
    await hold.release();
    await failed;
    assert.match(card.innerHTML, escapeLabel);
    assert.equal(rendered.document.activeElement, nodes.get('reviewQueueSelection'));
    assert.match(nodes.get('reviewQueueMessage').textContent, /Annotation access is required|Review update failed/);
    assert.equal(link.href, undefined);
    assert.equal(link.textContent, 'Export verdicts · Unsaved decision');
    if (layer === 'annotations') {
      run('stepReviewQueue(1)');
      assert.match(card.innerHTML, /chip-label">Claims/);
      assert.match(nodes.get('reviewQueueMessage').textContent, /Annotation access is required/);
      assert.equal(link.href, undefined);
    }
    if (layer === 'properties') {
      nodes.get('reviewDiscardWrite').click();
      assert.equal(link.href, href);
      assert.equal(nodes.get('reviewQueueNotice').hidden, true);
    }
  }

  const hold = await holdNextWrite(path);
  let saved;
  if (readExport || layer === 'properties') saved = startReject();
  else {
    nodes.get('reviewRetryWrite').click();
    saved = run('reviewWrites.get(currentJobId).get(reviewWriteKey(layer, id)).tail');
  }
  assert.equal(link.href, undefined);
  assert.equal(link['aria-disabled'], 'true');
  await hold.entered;
  const before = readExport && await readExport(href);
  run('stepReviewQueue(1)');
  assert.match(card.innerHTML, escapeLabel);
  await hold.release();
  await saved;
  assert.equal(link.href, href);
  assert.equal(nodes.get('reviewQueueNotice').hidden, true);
  assert.doesNotMatch(card.innerHTML, escapeLabel);
  const after = readExport && await readExport(href);
  if (readExport) {
    const row = snapshot => snapshot.tags.find(tag => tag.tag_id === id);
    assert.equal(row(before).reviewer_verdict, 'confirmed');
    assert.equal(row(after).reviewer_verdict, 'rejected');
    assert.equal(row(after).review_revision, row(before).review_revision + 1);
    assert.equal(after.exported_revision, before.exported_revision + 1);
  }
}

async function checkStaleOrdinarySetup(html, job, request, writes) {
  const demo = (await request('/static/demos/rich_motion.json')).json.cache;
  const ordinary = demo.job;
  const [annotation] = ordinary.result.annotations;
  const attempts = [];
  let removeAll, confirmRemove, toast;
  const { rendered } = queueSetup(html, job, {
    ordinary, review: job, annotation,
    _dismissedCache: {},
    _updateAnnotationSpanState() {}, _updateDetailDismissBtn() {},
    setTimeout() {}, clearTimeout() {},
    confirmTagRemoval(button, confirm, bulk) {
      assert.equal(bulk, true);
      confirmRemove = confirm;
    },
    fetch(url, options) {
      attempts.push(new URL(url).pathname);
      return fetchFixture(request)(url, options);
    },
  });
  rendered.isReviewSet = () => rendered.currentJob === job;
  const classes = new Set();
  const getNode = rendered.document.getElementById;
  const modal = getNode('cascadeModal');
  const checks = getNode('cascadeList');
  modal.classList = {
    add: value => classes.add(value),
    remove: value => classes.delete(value),
  };
  checks.querySelectorAll = () => [];
  Object.assign(rendered.document, {
    getElementById: id => id === 'undoToast' ? (toast?.isConnected ? toast : null) : getNode(id),
    addEventListener() {}, removeEventListener() {},
    body: { appendChild(element) { element.isConnected = true; } },
    createElement() {
      toast = {
        isConnected: false,
        remove() { this.isConnected = false; },
        classList: { contains: () => false },
        querySelector: selector => selector === '[data-bulk-remove-tag]' ? {
          addEventListener: (_event, callback) => { removeAll = callback; },
        } : null,
      };
      return toast;
    },
  });
  const run = code => vm.runInContext(code, rendered);
  run(section(html, 'function dismissOrdinaryJobControls(', 'let pollInterval')
    + section(html, 'async function dismissAnnotation(', 'function _updateAnnotationSpanState(')
    + section(html, 'let _undoToastTimer', 'function _showInfoToast(')
    + section(html, 'async function cascadePromote(', 'function highlightCascadeSpan(')
    + '\nsetCurrentJobId(ordinary.id); currentJob = ordinary;');
  await run('dismissAnnotation(annotation.id)');
  assert.match(toast.innerHTML, /<button data-bulk-remove-tag>Remove all 2<\/button>/);
  assert.match(section(html, 'function confirmTagRemoval(', 'function _hideTooltip('), /\['Remove', 'Cancel'\]/);
  removeAll({ currentTarget: {} });
  run('showCascadeModal([annotation], "old", "new", "Old", "New")');
  assert.match(html, /id="cascadeApplyBtn" onclick="applyCascadeSelections\(\)"/);
  assert.match(checks.innerHTML, /class="cascade-check"[^>]*checked/);
  assert.equal(classes.has('visible'), true);
  assert.match(section(html, "window.addEventListener('popstate'", '\n  checkHealth();'), /dismissOrdinaryJobControls\(\)/);
  run('setCurrentJobId(review.id); currentJob = review;');
  assert.equal(classes.has('visible'), false);
  assert.equal(toast.isConnected, false);
  confirmRemove();
  await run('Promise.all([applyCascadeSelections(), cascadePromote("old", "new", ["tag"], currentJob), bulkDismiss("old")])');
  assert.deepEqual(attempts, [`/enrich/${demo.jobId}/annotations/${annotation.id}/reject`]);
  assert.deepEqual(writes, [[annotation.id, 'reject']]);
}

async function checkFeedbackSetup(html, job, request, writes, scenario, holdNextWrite) {
  const displayed = structuredClone(job);
  const tag = displayed.result.annotations.find(tag => tag.id === 'force');
  const button = { dataset: { feedbackRating: 'down' }, addEventListener(event, handler) { this[event] = handler; } };
  const note = { value: 'Queued note', addEventListener(event, handler) { this[event] = handler; } };
  const { nodes, rendered } = queueSetup(html, displayed, {
    displayed: tag, _currentDetailCandidateId: tag.concepts[0].candidate_id,
    _currentDetailAnnId: null, _currentDetailIndividual: null,
    _annotationDataById: { force: tag },
    _feedbackCache: {}, _noteCache: {}, _dismissedCache: {},
    localStorage: { getItem: () => '' },
    _seedFeedbackCaches() {}, _seedDismissedCache() {},
    _rerenderAnnotatedTextNow() {}, renderConceptsList() {},
    renderPropertiesTab() {}, renderIndividualsTab() {}, annotationSpanForId: () => null,
    fetch: fetchFixture(request),
  });
  vm.runInContext(section(html, 'function submitReviewFeedback(', 'async function submitFeedback(')
    + section(html, 'const reviewNoteDrafts', 'function saveDetailNote('), rendered);
  const notes = rendered.document.getElementById('detailNotes');
  notes.querySelectorAll = () => notes.innerHTML.includes('data-feedback-rating') ? [button] : [];
  const getNode = rendered.document.getElementById;
  rendered.document.getElementById = id => {
    if (id === 'detailFeedbackNote' && notes.innerHTML.includes('id="detailFeedbackNote"')) return note;
    return getNode(id);
  };
  const render = iriSource => vm.runInContext(`renderDetailNotes(${iriSource}, displayed.id)`, rendered);

  render('displayed.concepts[2].folio_iri');
  assert.doesNotMatch(notes.innerHTML, /data-feedback-rating|detailFeedbackNote/);
  render('displayed.concepts[0].folio_iri');
  assert.match(notes.innerHTML, /data-feedback-rating="up"/);
  if (scenario === 'sameCandidateIdentity') {
    assert.match(notes.innerHTML, /data-feedback-rating="up" aria-pressed="true"/);
    const original = structuredClone(expectation(tag));
    await vm.runInContext(`
      saveTagReview(displayed, "promote", displayed.concepts[1].candidate_id);
      saveTagReview(displayed, "reject");
    `, rendered);
    assert.match(nodes.get('reviewQueueMessage').textContent, /This tag changed.*force.*Excessive Force Claim/);
    assert.deepEqual(writes, [['force', 'swap']]);
    const current = job.result.annotations.find(item => item.id === 'force');
    assert.equal(current.concepts[0].reason, 'Different evidence, same class');
    assert.equal(current.concepts[0].folio_iri, tag.concepts[0].folio_iri);
    assert.notEqual(current.concepts[0].candidate_id, original.expected_primary.candidate_id);
    Object.assign(tag, structuredClone(current));
    render('displayed.concepts[0].folio_iri');
    assert.doesNotMatch(notes.innerHTML, /data-feedback-rating|detailFeedbackNote/);
    rendered._currentDetailCandidateId = current.concepts[0].candidate_id;
    render('displayed.concepts[0].folio_iri');
    assert.match(notes.innerHTML, /data-feedback-rating="up" aria-pressed="false"/);
  } else {
    const run = code => vm.runInContext(code, rendered);
    const exportLink = nodes.get('reviewExportLink');
    const notice = nodes.get('reviewQueueNotice');
    const message = nodes.get('reviewQueueMessage');
    const href = base + origin + '/review-export';
    const assertExport = (text, enabled) => {
      assert.deepEqual([exportLink.textContent, exportLink.href, exportLink['aria-disabled']],
        [text, enabled ? href : undefined, String(!enabled)]);
    };
    if (scenario === 'feedbackSnapshots') {
      assert.match(html, /id="reviewQueueNotice" hidden>\s*<span id="reviewQueueMessage" role="alert"><\/span>/);
      assertExport('Export verdicts', true);
      assert.equal(notice.hidden, true);
      note.value = 'Initial note';
      button.click();
      assertExport('Export verdicts · Saving…', false);
      assert.equal(notice.hidden, true);
      await run('reviewWrites.get(currentJobId).get(reviewWriteKey("annotations", displayed.id)).tail');
      assertExport('Export verdicts · Unsaved decision', false);
      assert.equal(notice.hidden, false);
      assert.equal(message.textContent, 'This tag changed: Excessive Force Claim (force). Current concept: Excessive Force Claim.');
      assert.deepEqual(writes, []);
      Object.assign(tag, structuredClone(displayed.result.annotations.find(item => item.id === tag.id)));
      render('displayed.concepts[0].folio_iri');
      assert.match(notes.innerHTML, /Updated elsewhere<\/textarea>/);
      note.value = 'Queued note';
    }
    note.input();
    if (scenario === 'feedbackSnapshots') assertExport('Export verdicts · Unsaved decision', false);
    note.blur({ relatedTarget: null });
    if (scenario === 'feedbackSnapshots') assertExport('Export verdicts · Saving…', false);
    else assertExport('Export verdicts', true);
    const confirm = scenario === 'feedbackSnapshots' ? holdNextWrite(origin + '/annotations/force/confirm') : null;
    const saved = run('saveTagReview(displayed, "confirm")');
    if (confirm) {
      try {
        await confirm.entered;
        assert.deepEqual(writes, [['force', 'note', 'Queued note']]);
        assert.equal(message.textContent, '');
        assert.equal(notice.hidden, true);
        assertExport('Export verdicts · Saving…', false);
      } finally {
        confirm.release();
      }
    }
    await saved;
    assert.equal(nodes.get('reviewQueueProgress').textContent, '1 of 6 reviewed');
    assert.equal(message.textContent, '');
    assert.equal(notice.hidden, true);
    assertExport('Export verdicts', true);
    if (scenario === 'unratedNoteDraft') {
      assert.deepEqual(writes, [['force', 'confirm']]);
    } else {
      assert.deepEqual(writes, [['force', 'note', 'Queued note'], ['force', 'confirm', 1]]);
    }
    Object.assign(tag, structuredClone(job.result.annotations.find(item => item.id === 'force')));
    render('displayed.concepts[0].folio_iri');
    assert.match(notes.innerHTML, /Queued note<\/textarea>/);
  }
}

async function checkRapidSetup(html, job, request, writes, scenario) {
  const [layer, id, promoted] = rapidLayers[scenario];
  const displayed = structuredClone(job);
  const tag = displayed.result[layer].find(tag => tag.id === id);
  const alternative = targetId(tag, layer);
  const attempts = [];
  const fetch = fetchFixture(request);
  const { nodes, rendered } = queueSetup(html, displayed, {
    tag, layer, alternative,
    _currentDetailAnnId: null, _currentDetailIndividual: null, _currentDetailCandidateId: null,
    _feedbackCache: {}, _noteCache: {}, _dismissedCache: {},
    _seedFeedbackCaches() {}, _seedDismissedCache() {},
    _rerenderAnnotatedTextNow() {}, renderConceptsList() {},
    renderPropertiesTab() {}, renderIndividualsTab() {},
    annotationSpanForId: () => null,
    fetch(url, options) {
      if (options.method === 'POST') attempts.push(new URL(url).pathname.slice(origin.length));
      return fetch(url, options);
    },
  });
  const link = nodes.get('reviewExportLink');
  const href = link.href;
  await vm.runInContext(`
    selectReviewQueueTag(null, tag, layer, false);
    saveTagReview(tag, "promote", alternative, layer);
    stepReviewQueue(1);
    stepReviewQueue(-1);
    selectReviewQueueTag(null, accumulatedAnnotations.find(tag => tag.id === 'complaint'), "annotations", false);
    if (!isReviewTag(reviewQueueSelection, layer, tag.id)) throw new Error("Selection moved before drain");
    saveTagReview(tag, "reject", undefined, layer);
  `, rendered);
  assert.match(nodes.get('reviewQueueCurrent').innerHTML, new RegExp('chip-label">' + promoted));
  assert.ok(nodes.get('reviewQueueMessage').textContent.includes('(' + id + ')'));
  assert.ok(nodes.get('reviewQueueMessage').textContent.includes('Current concept: ' + promoted));
  assert.equal(link.textContent, 'Export verdicts · Unsaved decision');
  assert.equal(link.href, undefined);
  assert.equal(rendered.document.activeElement, nodes.get('reviewQueueSelection'));
  assert.deepEqual(attempts, [`/${layer}/${id}/swap`, `/${layer}/${id}/reject`]);
  assert.deepEqual(writes, [[id, 'swap']]);

  if (layer === 'annotations') {
    nodes.get('reviewDiscardWrite').click();
    assert.equal(nodes.get('reviewQueueNotice').hidden, true);
    assert.equal(link.href, href);
    assert.deepEqual(writes, [[id, 'swap']]);
  }
  const current = displayed.result[layer].find(tag => tag.id === id);
  rendered.tag = current;
  await vm.runInContext(`
    saveTagReview(tag, "confirm", undefined, layer);
    selectReviewQueueTag(null, accumulatedAnnotations.find(tag => tag.id === 'complaint'), "annotations", false);
    if (!isReviewTag(reviewQueueSelection, layer, tag.id)) throw new Error("Deferred click moved early");
    reviewWrites.get(currentJobId).get(reviewWriteKey(layer, tag.id)).tail;
  `, rendered);
  assert.match(nodes.get('reviewQueueCurrent').innerHTML, /chip-label">Complaint/);
  assert.equal(nodes.get('reviewQueueNotice').hidden, true);
  assert.equal(link.href, href);
  assert.deepEqual(writes, [[id, 'swap'], [id, 'confirm']]);
}

async function checkDetailNavigationSetup(html, job, request, writes) {
  const [individual] = job.result.individuals;
  const classTag = job.result.annotations.find(tag => tag.id === individual.class_links[0].annotation_id);
  const details = Object.fromEntries(await Promise.all(
    [individual.class_links[0], ...classTag.concepts].map(async candidate => {
      const iri = candidate.folio_iri;
      const detail = await request('/concepts/_?iri=' + encodeURIComponent(iri));
      assert.equal(detail.json?.iri, iri);
      return [iri, detail.json];
    }),
  ));
  let dispatch;
  const { nodes, rendered } = queueSetup(html, job, {
    _annotationDataById: { [classTag.id]: classTag },
    _currentDetailIndividual: { id: individual.id },
    _currentDetailAnnId: classTag.id,
    _conceptDetailCache: {}, detail: details[individual.class_links[0].folio_iri],
    _dismissedCache: {}, ontologyForIri: () => 'folio', fetch: fetchFixture(request),
    getBranchColor: () => '#333333',
    navigateToAnnotation(id) {
      assert.equal(id, classTag.id);
      vm.runInContext('selectReviewQueueTag(null, _annotationDataById.force, "annotations", false)', rendered);
    },
  });
  await vm.runInContext(section(html, 'const _conceptsTabCollapsed', 'function renderDetailInfo(')
    + section(html, 'let _conceptsRenderGeneration', 'function renderTriples(')
    + '\nrenderConceptsList(accumulatedAnnotations, accumulatedIndividuals);', rendered);
  assert.match(nodes.get('conceptsList').innerHTML, /data-annotation-target="force"[^]*Excessive Force Claim/);
  vm.runInContext(section(html, 'function renderIndividualsTab(', 'function renderPropertiesTab(')
    + '\nrenderIndividualsTab(accumulatedIndividuals);', rendered);
  assert.match(nodes.get('individualsList').innerHTML, /data-ind-id="vale"[^]*Officer Vale/);
  Object.assign(rendered._conceptDetailCache, details);
  rendered.document.addEventListener = (type, listener) => { if (type === 'click') dispatch = listener; };
  vm.runInContext(section(html, "document.addEventListener('click', event => {\n  const control", '// Detail Panel')
    + section(html, 'const _ancestryCollapsed', '// Concepts Tab — Hierarchy Tree')
    + '\nselectReviewQueueTag(null, accumulatedIndividuals[0], "individuals", false); _showAltsInHierarchy = true; renderAncestryTree(detail);', rendered);
  const hierarchy = nodes.get('detailAncestry');
  assert.match(hierarchy.innerHTML, /data-individual-target="vale"[^]*Police Officer/);
  assert.match(hierarchy.innerHTML, /data-annotation-target="force"[^]*Civil Rights Claim/);
  assert.doesNotMatch(hierarchy.innerHTML, /data-hierarchy-(promote|candidate-id)|alt-promote-icon/);
  assert.equal(hierarchy.onclick, null);
  dispatch({ target: { closest: () => ({ dataset: { annotationTarget: classTag.id } }) } });
  const card = nodes.get('reviewQueueCurrent').innerHTML;
  assert.match(card, /role="group" aria-label="Concept label"><strong class="chip-label">Excessive Force Claim<\/strong>/);
  assert.match(card, /class="review-queue-excerpt" role="group" aria-label="Tagged text excerpt">Excessive Force Claim<\/div>/);
  assert.deepEqual(writes, []);
}

function checkClassPickerSetup(html, job, writes) {
  let dispatch;
  const [force, overlap] = ['force', 'overlap'].map(id => job.result.annotations.find(tag => tag.id === id));
  const span = {
    dataset: { annId: overlap.id, annIds: JSON.stringify([overlap.id, force.id]) },
    getBoundingClientRect: () => ({ top: 5, bottom: 10 }),
  };
  const { nodes, rendered } = queueSetup(html, job, {
    span, _annotationDataById: { force, overlap }, _positionTooltip() {}, loadConceptDetail() {}, _tooltipTrigger: null,
    window: { innerHeight: 100 },
  });
  rendered.document.addEventListener = (type, listener) => { if (type === 'click') dispatch = listener; };
  vm.runInContext(section(html, "document.addEventListener('click', event => {\n  const control", '// Detail Panel')
    + section(html, 'function spanIds(', 'function annotationSpanForId('), rendered);
  const tooltip = rendered.document.getElementById('tooltip');
  const picker = { addEventListener(_type, listener) { this.change = listener; }, focus() {} };
  let visible = false;
  tooltip.classList = { add() { visible = true; }, remove() { visible = false; } };
  tooltip.querySelector = selector => selector === 'select' && tooltip.innerHTML.includes('<select') ? picker : null;
  vm.runInContext('showReviewTagPopover(span, span.dataset.annId, false)', rendered);
  assert.match(tooltip.innerHTML, /aria-label="Class tag"/);
  assert.doesNotMatch(tooltip.innerHTML, /data-review-action/);
  picker.change({ target: { value: force.id } });
  assert.match(nodes.get('reviewQueueCurrent').innerHTML, /data-review-tag="force" data-review-layer="annotations"/);
  picker.change({ target: { value: overlap.id } });
  assert.match(nodes.get('reviewQueueCurrent').innerHTML, /data-review-tag="overlap" data-review-layer="annotations"/);
  const swapButton = { closest: selector => selector.includes('#reviewQueueCurrent button[data-review-action]') ? swapButton : null };
  dispatch({ target: swapButton });
  assert.equal(visible, true, 'Queue verdict clicks must leave the popover available for conflict refresh');
  dispatch({ target: { closest: () => null } });
  assert.equal(visible, false);
  assert.deepEqual(writes, []);
}

function checkPropertyCardPickerSetup(html, job) {
  let dispatch;
  let cardClick;
  const [property, other] = job.result.properties;
  const span = {
    dataset: { propId: property.id, propIds: JSON.stringify([property.id, other.id]) },
    style: {}, scrollIntoView() {},
  };
  const { nodes, rendered } = queueSetup(html, job, {
    _propertyDataById: { [property.id]: property, [other.id]: other },
    escapeAttr: String, escapeHtml: String, CSS: { escape: String },
    switchTab() {}, setTimeout() {}, _positionTooltip() {},
  });
  const card = { dataset: { propId: property.id }, addEventListener(_type, callback) { cardClick = callback; } };
  const list = rendered.document.getElementById('propertiesList');
  list.querySelectorAll = () => [card];
  rendered.document.querySelector = selector => selector.startsWith('.property-span') ? span : {};
  rendered.document.addEventListener = (type, listener) => { if (type === 'click') dispatch = listener; };
  const tooltip = rendered.document.getElementById('tooltip');
  const picker = { addEventListener(_type, listener) { this.change = listener; }, focus() {} };
  let visible = false;
  tooltip.classList = { add() { visible = true; }, remove() { visible = false; } };
  tooltip.querySelector = selector => selector === 'select' && tooltip.innerHTML.includes('<select') ? picker : null;
  vm.runInContext(section(html, "document.addEventListener('click', event => {\n  const control", '// Detail Panel')
    + section(html, 'function showPropertyTooltip(', 'function annotationSpanForId(')
    + section(html, 'function renderPropertiesTab(', 'let PROPOSITION_TYPES')
    + '\nrenderPropertiesTab(accumulatedProperties);', rendered);
  cardClick();
  dispatch({ target: { closest: selector => selector.includes('#propertiesList') ? card : null } });
  assert.equal(visible, true);
  assert.match(tooltip.innerHTML, /Claims · Unreviewed/);
  picker.change({ target: { value: other.id } });
  assert.match(nodes.get('reviewQueueCurrent').innerHTML, /chip-label">Alleges/);
  dispatch({ target: { closest: () => null } });
  assert.equal(visible, false);
}

function checkOverlapSetup(html, job) {
  const tooltip = {
    innerHTML: '', classList: { add() {} },
    querySelector: () => null, querySelectorAll: () => [],
  };
  const propertyTags = Object.fromEntries(job.result.properties.map(tag => [tag.id, tag]));
  const individualTags = Object.fromEntries(job.result.individuals.map(tag => [tag.id, tag]));
  const context = vm.createContext({
    isReviewSet: () => true, escapeAttr: String, escapeHtml: String, httpUrl: value => value,
    _propertyDataById: propertyTags, _individualDataById: individualTags,
    selectReviewQueueTag: () => true, _positionTooltip: () => {}, _loadIndividualClassDetail: () => {},
    getBranchColor: () => '#ff0000', document: { getElementById: () => tooltip },
  });
  const section = (start, end) => html.slice(html.indexOf(start), html.indexOf(end, html.indexOf(start)));
  vm.runInContext([
    section('function overlapSpanState(', 'function showIndividualTooltip('),
    section('function showPropertyTooltip(', 'function annotationSpanForId('),
    section('function primaryIndividualClass(', 'function reviewCandidates('),
    section('const reviewVerdictLabels', 'let reviewQueueJobId'),
    section('function _showIndividualMultiOverlay(', 'function repositionTooltip('),
  ].join('\n'), context);
  const propertyIds = Object.keys(propertyTags);
  const indIds = Object.keys(individualTags);
  vm.runInContext(`
    const ids = ${JSON.stringify(propertyIds)};
    const covering = ids.map(id => _propertyDataById[id]);
    const text = _buildPropertySpan(covering[0], 'Claim', covering);
    if (!text.includes('data-prop-ids')) throw new Error('Missing overlap picker target');
    showPropertyTooltip(null, { dataset: { propId: ids[0], propIds: JSON.stringify(ids) } });
  `, context);
  assert.match(tooltip.innerHTML, /Claims · Unreviewed/);
  assert.match(tooltip.innerHTML, /Alleges · Rejected/);
  vm.runInContext(`_showIndividualMultiOverlay(document.getElementById('tooltip'), {}, ${JSON.stringify(indIds)})`, context);
  assert.match(tooltip.innerHTML, /Officer Vale[\s\S]*?Unreviewed[\s\S]*?Second Vale[\s\S]*?Rejected/);
}

async function checkOrdinaryFallbackSetup(html, job, request) {
  const force = job.result.annotations.find(tag => tag.id === 'force');
  const link = job.result.individuals[0].class_links[0];
  let detail;
  const node = { style: {}, classList: { add() {} } };
  const context = vm.createContext({
    currentJob: job, link, _annotationDataById: { force }, _conceptDetailCache: {},
    _currentDetailIriHash: null, _currentDetailAnnId: null, _currentDetailIndividual: null, _currentDetailCandidateId: null,
    isReviewSet: () => false, fullConceptIri: value => value,
    conceptEndpoint: iri => '/concepts/_?iri=' + encodeURIComponent(iri),
    fetch: async endpoint => ({ ok: ((await request(endpoint)).status ?? 200) < 400 }),
    document: { getElementById: () => node }, console: { error() {} }, showDetailPanel() {},
    renderAncestryTree() {}, renderDetailInfo(value) { detail = value; }, renderOverlapDetail() {},
    renderDetailAlternatives() {}, renderDetailLineage() {}, renderDetailIndividuals() {}, renderDetailDag() {},
    renderDetailNotes() {}, renderDetailGraphButton() {}, renderDetailDismissBtn() {},
  });
  const section = (start, end) => html.slice(html.indexOf(start), html.indexOf(end, html.indexOf(start)));
  vm.runInContext([
    'let _showAltsInHierarchy;',
    section('function _loadIndividualClassDetail(', 'function showPropertyTooltip('),
    section('function fallbackDetailFromBaked(', 'async function loadConceptDetail('),
    section('async function loadConceptDetail(', '// Collapse state for ancestry tree nodes'),
  ].join('\n'), context);
  await vm.runInContext('_loadIndividualClassDetail(link, "vale")', context);
  assert.equal(detail.definition, 'Baked class definition');
  assert.deepEqual(structuredClone(detail.synonyms), ['Baked class alias']);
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
    const { job, writes, releaseCatalog, holdNextWrite } = await openFixture({ newPage: async () => page }, scenario);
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
      checkLayerQueueSetup(html, job, scenario);
      const [property] = job.result.properties;
      const [individual] = job.result.individuals;
      const propertyRoute = origin + '/properties/' + property.id;
      const individualRoute = origin + '/individuals/' + individual.id;
      const swapped = await request(propertyRoute + '/swap', 'POST', {
        ...expectation(property, 'properties'), candidate_id: targetId(property, 'properties'),
      });
      assert.equal(swapped.json.annotation.folio_label, 'Asserted');
      for (const action of ['reject', 'restore', 'confirm']) {
        const expected = expectation(individual, 'individuals');
        const saved = await request(individualRoute + '/' + action, 'POST', expected);
        assert.equal(saved.json.annotation.review_revision, expected.review_revision + 1);
      }
      assert.deepEqual(writes, [
        ['claim-property', 'swap'], ['vale', 'reject'], ['vale', 'restore'], ['vale', 'confirm'],
      ]);
    }
    if (scenario === 'layerIdentityAndRendering') {
      checkLayerQueueSetup(html, job, scenario);
      const [property] = job.result.properties;
      const force = job.result.annotations.find(tag => tag.id === property.id);
      const saved = await request(origin + '/properties/force/confirm', 'POST', expectation(property, 'properties'));
      assert.equal(saved.json.annotation.reviewer_verdict, 'confirmed');
      assert.equal(force.reviewer_verdict, undefined);
      assert.deepEqual(writes, [['properties', 'force', 'confirm']]);
    }
    if (scenario === 'unlinkedIndividual') {
      const [person] = job.result.individuals;
      const swap = () => request(origin + '/individuals/vale/swap', 'POST', {
        ...expectation(person, 'individuals'), candidate_id: targetId(person, 'individuals'),
      });
      assert.equal(expectation(person, 'individuals').expected_primary.folio_iri, null);
      const noClassId = targetId(person, 'individuals', 0);
      assert.deepEqual((await swap()).json.annotation.alternates, [null]);
      assert.equal(targetId(person, 'individuals'), noClassId);
      assert.deepEqual((await swap()).json.annotation.class_links, []);
      assert.equal(targetId(person, 'individuals', 0), noClassId);
    }
    if (rapidLayers[scenario]) await checkRapidSetup(html, job, request, writes, scenario);
    if (scenario === 'detailNavigation') await checkDetailNavigationSetup(html, job, request, writes);
    if (scenario === 'popoverConflict') checkClassPickerSetup(html, job, writes);
    if (scenario === 'propertyCardPicker') checkPropertyCardPickerSetup(html, job);
    if (scenario === 'reviewReimport') {
      const { nodes, rendered } = queueSetup(html, job);
      assert.equal(nodes.get('reviewReimportNotice').hidden, false);
      assert.match(html, /id="reviewReimportNotice"[^>]*>Re-import this review set/);
      assert.equal(nodes.get('reviewExportLink').hidden, true);
      assert.doesNotMatch(nodes.get('reviewQueueCurrent').innerHTML, /data-review-action/);
      vm.runInContext('const EXPORT_FORMATS = [];' + section(html, 'function renderExportButtons(', '// Synthetic Document Generator')
        + '\nrenderExportButtons();', rendered);
      assert.equal(nodes.get('exportOptions').hidden, true);
      assert.match(nodes.get('exportButtons').innerHTML, /role="status">Re-import this review set/);
      assert.doesNotMatch(nodes.get('exportButtons').innerHTML, /<button/);
    }
    if (exportLayers[scenario]) await checkExportSetup(html, job, request, scenario, { holdNextWrite });
    if (scenario === 'staleOrdinaryControls') await checkStaleOrdinarySetup(html, job, request, writes);
    if (['sameCandidateIdentity', 'unratedNoteDraft'].includes(scenario)) {
      await checkFeedbackSetup(html, job, request, writes, scenario);
    }
    if (scenario === 'overlappingLayerVerdicts') {
      const secondProperty = job.result.properties[1];
      const secondIndividual = job.result.individuals[1];
      for (const [layer, tag] of [['properties', secondProperty], ['individuals', secondIndividual]]) {
        const rejected = await request(origin + '/' + layer + '/' + tag.id + '/reject', 'POST', expectation(tag, layer));
        assert.equal(rejected.json.annotation.reviewer_verdict, 'rejected');
      }
      checkOverlapSetup(html, job);
    }
    if (scenario === 'ordinaryIndividualFallback') await checkOrdinaryFallbackSetup(html, job, request);
    if (scenario === 'feedbackSnapshots') {
      const force = job.result.annotations.find(tag => tag.id === 'force');
      await checkFeedbackSetup(html, job, request, writes, scenario, holdNextWrite);
      assert.equal(force.review_revision, 2);
    }
    if (job.review_capability?.can_write) {
      const id = scenario === 'importedStrings' ? oddTagId : scenario === 'popoverConflict' ? 'overlap' : 'force';
      const route = origin + '/annotations/' + encodeURIComponent(id) + '/';
      const tag = job.result.annotations.find(annotation => annotation.id === id);
      assert.equal((await request(route + 'lineage')).json.annotation_id, id);
      const displayed = expectation(tag);
      if (['reviewConflict', 'popoverConflict', ...sameLabelScenarios].includes(scenario)) {
        const index = sameLabelScenarios.includes(scenario) ? 2 : 1;
        const stale = await request(route + 'swap', 'POST', { ...displayed, candidate_id: targetId(tag, 'annotations', index) });
        assert.equal(stale.status, 409);
        assert.equal(tag.review_revision, 1);
        if (scenario === 'sameLabelConflict') {
          const retry = await request(route + 'swap', 'POST', { ...expectation(tag), candidate_id: targetId(tag, 'annotations') });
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

async function checkRealExport() {
  // pytest passes requests to the real FastAPI app via its in-process ASGI transport.
  const input = readline.createInterface({ input: process.stdin });
  const pending = new Map();
  let next = 0;
  input.on('line', line => {
    const { id, result } = JSON.parse(line);
    pending.get(id)(result);
    pending.delete(id);
  });
  const call = (operation, args = {}) => new Promise(resolve => {
    const id = next++;
    pending.set(id, resolve);
    process.stdout.write(JSON.stringify({ id, operation, ...args }) + '\n');
  });
  const request = (url, method = 'GET', body = null) => call('request', { url, method, body });
  try {
    const { status, json: job } = await request(origin);
    assert.equal(status, 200);
    await checkExportSetup(read('index.html'), job, request, selectedScenario, {
      async holdNextWrite() {
        await call('hold');
        return { entered: call('entered'), release: () => call('release') };
      },
      async readExport(href) {
        const { status, json } = await request(new URL(href).pathname);
        assert.equal(status, 200);
        return json;
      },
    });
    process.stdout.write('PASS real route ' + selectedScenario + '\n');
  } finally {
    input.close();
    process.stdin.pause();
  }
}

(async () => {
  if (modulePath === '--setup-only') {
    await checkSetups();
    return;
  }
  if (modulePath === '--real-export') {
    await checkRealExport();
    return;
  }
  const { chromium } = require(modulePath);
  let browser;
  try { browser = await chromium.launch(); } catch (error) { console.error(error.message); process.exit(3); }
  try {
    const { page, errors, writes, releaseCatalog, holdNextWrite } = await openFixture(browser, selectedScenario);
    await scenarios[selectedScenario](page, writes, selectedScenario, releaseCatalog, holdNextWrite);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
