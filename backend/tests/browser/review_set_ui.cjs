// Real frontend and baked fixtures with local request stubs. Backend persistence
// and export are covered separately through the FastAPI routes.
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const readline = require('node:readline');
const vm = require('node:vm');
const { randomUUID } = require('node:crypto');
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
const recoveryScenarios = {
  networkFailure: { error: 'failed' },
  timeoutSaved: { timeout: true, afterCommit: true },
  timeoutUnsaved: { timeout: true },
  recoveryFailure: { status: 500, cancelStatus: 503 },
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
  if (job.review_set) job.review_export_revision = 0;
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
  if (exportLayers[scenario] || ['overlappingLayerVerdicts', 'propertyCardPicker'].includes(scenario)) {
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
  const holds = [];
  const operations = new Map();
  const holdRequest = (pathname, { method = 'POST', status, error, afterCommit } = {}) => {
    let started, release, finish;
    const entered = new Promise(resolve => { started = resolve; });
    const gate = new Promise(resolve => { release = resolve; });
    const finished = new Promise(resolve => { finish = resolve; });
    const matches = path => typeof pathname === 'string' ? pathname === path : pathname.test(path);
    holds.push({ matches, method, status, error, afterCommit, started, gate, finish });
    return { entered, release, finished };
  };
  const holdNextWrite = (pathname, status) => holdRequest(pathname, { status });
  const requests = [];
  const conflict = route => route.fulfill({ status: 409, json: { detail: 'This tag changed. Review the current tag and try again.' } });
  const wire = target => target.route('**/*', async route => {
    const url = new URL(route.request().url());
    if (url.origin !== base) return route.fulfill({ status: 404, body: '' });
    const method = route.request().method();
    const at = holds.findIndex(item => item.method === method && item.matches(url.pathname));
    const requestHold = at >= 0 ? holds.splice(at, 1)[0] : null;
    if (url.pathname.startsWith(origin)) requests.push([method, url.pathname]);
    const deliver = async options => {
      requestHold?.finish(options);
      try { return await route.fulfill(options); } catch (error) {
        if (!requestHold) throw error;
      }
    };
    const respond = async options => {
      if (requestHold?.afterCommit) {
        requestHold.started();
        await requestHold.gate;
        // Reload and timeout can close this request after the server has saved it.
      }
      return deliver(options);
    };
    const json = body => respond({ json: body });
    if (requestHold && !requestHold.afterCommit) {
      requestHold.started();
      await requestHold.gate;
      if (requestHold.error) return route.abort(requestHold.error);
      if (requestHold.status) return deliver({ status: requestHold.status, json: {} });
    }
    let operationId;
    const cancellation = url.pathname.match(/\/review-operations\/([^/]+)\/cancel$/);
    if (cancellation) {
      assert.equal(method, 'POST');
      operationId = cancellation[1];
      assert.match(operationId, /^[0-9a-f-]{36}$/);
      if (!operations.has(operationId)) operations.set(operationId, { outcome: 'cancelled' });
      return json(operations.get(operationId));
    }
    if (job.review_set && url.pathname.startsWith(origin) && method !== 'GET') {
      operationId = route.request().postDataJSON()?.operation_id;
      assert.match(operationId ?? '', /^[0-9a-f-]{36}$/);
      const recorded = operations.get(operationId);
      if (recorded?.outcome === 'cancelled') return deliver({ status: 409, json: { detail: 'This review operation was cancelled.' } });
      if (recorded) return json(recorded.result);
    }
    const commit = (result, status = 200) => {
      result = { ...result, review_export_revision: ++job.review_export_revision };
      operations.set(operationId, { outcome: 'committed', result: structuredClone(result) });
      return respond({ status, json: result });
    };
    if (url.pathname === '/') return route.fulfill({ contentType: 'text/html', body: read('index.html') });
    if (url.pathname === '/review-sets') {
      if (scenario === 'catalogFailed') return route.abort('failed');
      if (scenario === 'catalogPending') await catalogGate;
      if (!job.review_set || !job.review_capability.enabled) return route.fulfill({ status: 404, json: { detail: 'Not Found' } });
      return json([{ job_id: job.id, title: job.review_set }]);
    }
    if (url.pathname === origin) return json(job);
    if (job.review_set && [origin + '/review-export', origin + '/export'].includes(url.pathname)
        && url.searchParams.get('revision') !== String(job.review_export_revision)) {
      return deliver({ status: 409, json: { detail: 'This review set changed. Refresh it before exporting.' } });
    }
    if (url.pathname === origin + '/post-job' && method === 'PATCH') {
      const body = route.request().postDataJSON();
      return commit({ job_id: job.id, job_status: 'completed', post_job: {
        review: body.review_before_continuing ? 'required' : 'skipped', revision: 1,
      } });
    }
    if (url.pathname === origin + '/review-export') {
      const identity = { job_id: job.id, document_id: job.id };
      const tags = ['annotations', 'properties', 'individuals'].flatMap(layer =>
        job.result[layer].map(tag => ({ ...identity, tag_id: tag.id, span: tag.span,
          layer: { annotations: 'class', properties: 'property', individuals: 'individual' }[layer],
          reviewer_verdict: tag.reviewer_verdict ?? 'unreviewed' })));
      return respond({
        json: { ...identity, tags, job_content: job.result.metadata?.review_source ?? null,
          exported_revision: job.review_export_revision, original_unrecoverable_count: 0 },
        headers: { 'Content-Disposition': `attachment; filename="review-${job.id}.json"` },
      });
    }
    if (url.pathname === origin + '/export') {
      if (job.reimport_required) return route.fulfill({ status: 409, json: {} });
      return respond({
        json: structuredClone(Object.fromEntries(['annotations', 'properties', 'individuals'].map(layer =>
          [layer, job.result[layer].filter(tag => tag.state !== 'rejected')]))),
        headers: job.review_set ? { 'X-Review-Export-Revision': String(job.review_export_revision) } : {},
      });
    }
    if (url.pathname === '/feedback/insights/' + job.id) return json(insights);
    if (url.pathname === origin + '/feedback') {
      assert.ok(['feedbackSnapshots', 'unratedNoteDraft'].includes(scenario));
      assert.equal(route.request().method(), 'POST');
      const { annotation_id, rating, comment, note_only, operation_id, note_version, ...expected } = route.request().postDataJSON();
      assert.equal(annotation_id, 'force');
      if (note_only) {
        assert.deepEqual(expected, { layer: 'annotations', expected_primary: expectation(force).expected_primary });
        assert.equal(rating, undefined);
        force.feedback ??= [{ rating: 'note', review_primary: expected.expected_primary }];
        const item = force.feedback.find(entry => entry.review_primary.candidate_id === expected.expected_primary.candidate_id);
        assert.equal(note_version, item.note_version ?? 0);
        item.comment = comment;
        item.note_version = note_version + 1;
        writes.push([annotation_id, 'note', comment]);
        return commit({ annotation: force }, 201);
      }
      if (rating === 'down') {
        assert.deepEqual(expected, expectation(force));
        force.review_revision = (force.review_revision ?? 0) + 1;
        job.review_export_revision++;
        force.feedback = [{ rating: 'up', comment: 'Updated elsewhere', review_primary: expected.expected_primary }];
        return route.fulfill({ status: 409, json: { detail: 'This tag changed. Review the current tag and try again.' } });
      }
      assert.deepEqual(expected, expectation(force));
      force.review_revision = (force.review_revision ?? 0) + 1;
      force.feedback = [{ rating, comment, review_primary: expected.expected_primary, review_revision: expected.review_revision }];
      writes.push([annotation_id, 'feedback', expected.review_revision, comment]);
      return commit({ annotation: force }, 201);
    }
    if (/^\/(properties|individuals)\//.test(url.pathname.slice(origin.length))) {
      assert.equal(route.request().method(), 'POST');
      const [layer, id, action] = url.pathname.slice(origin.length + 1).split('/');
      const tag = job.result[layer].find(item => item.id === id);
      assert.ok(tag);
      const { candidate_id: target, operation_id, ...precondition } = route.request().postDataJSON();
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
      return commit({ annotation: tag });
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
      const { candidate_id: target, operation_id, ...precondition } = payload ?? {};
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
        job.review_export_revision++;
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
        job.review_export_revision++;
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
      return commit({ annotation });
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
  await wire(page);
  const openPeer = async () => {
    const peer = await browser.newPage();
    peer.on('pageerror', error => errors.push(error.message));
    await wire(peer);
    return peer;
  };
  return { page, errors, writes, job, releaseCatalog, holdNextWrite, holdRequest, requests, openPeer };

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
  await page.locator('#reviewQueueMessage').filter({ hasText: /Annotation access is required/ }).waitFor();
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

async function reviewWriteResponse(page, id, action, activate) {
  const url = base + origin + '/annotations/' + encodeURIComponent(id) + '/' + action;
  const [response] = await Promise.all([
    page.waitForResponse(reply => reply.url() === url && reply.request().method() === 'POST'),
    activate(),
  ]);
  return response;
}

const verdictFilename = `review-${fixture.cache.job.id}.json`;
const regularFilename = `folio-enrich-${fixture.cache.job.id.slice(0, 8)}.json`;

async function assertJsonDownload(page, query, filename, activate) {
  const url = base + origin + query;
  const [response, file] = await Promise.all([
    page.waitForResponse(reply => reply.url() === url && reply.request().method() === 'GET'),
    page.waitForEvent('download'),
    activate(),
  ]);
  assert.equal(response.status(), 200);
  assert.equal(await file.failure(), null);
  assert.equal(file.suggestedFilename(), filename);
  const bytes = fs.readFileSync(await file.path());
  assert.deepEqual(bytes, await response.body());
  return { response, payload: JSON.parse(bytes.toString('utf8')) };
}

async function assertVerdictDownload(page, button, revision, expected, activate = () => button.evaluate(el => { el.click(); })) {
  const { payload } = await assertJsonDownload(page, '/review-export?revision=' + revision, verdictFilename, activate);
  assert.equal(payload.job_id, fixture.cache.job.id);
  assert.equal(payload.exported_revision, revision);
  for (const [id, verdict] of Object.entries(expected)) {
    assert.equal(payload.tags.find(tag => tag.tag_id === id)?.reviewer_verdict, verdict, id);
  }
  return payload;
}

async function assertRegularDownload(page, button, revision) {
  const { response, payload } = await assertJsonDownload(page, '/export?format=json&revision=' + revision,
    regularFilename, () => button.click());
  // Regular JSON carries the revision in the response header. The bytes above
  // are checked against that response and callers check which tags survived.
  assert.equal(await response.headerValue('X-Review-Export-Revision'), String(revision));
  return payload;
}

async function verdictDownloadCleanup(page) {
  await page.goto(base + '/?job=' + fixture.cache.job.id);
  const button = page.getByRole('button', { name: 'Export verdicts', exact: true });
  await button.waitFor();
  assert.equal(await button.count(), 1);
  const downloadLinks = page.locator('a[download], [href*="/review-export"]');
  assert.equal(await downloadLinks.count(), 0);
  await page.evaluate(() => {
    window.downloadAnchors = [];
    const observer = new MutationObserver(records => {
      for (const record of records) {
        for (const [action, nodes] of [['added', record.addedNodes], ['removed', record.removedNodes]]) {
          for (const node of nodes) {
            if (node instanceof HTMLAnchorElement && node.hasAttribute('download')) {
              window.downloadAnchors.push({ action, name: node.download, href: node.href });
            }
          }
        }
      }
    });
    observer.observe(document.body, { childList: true });
  });
  const expected = {
    complaint: 'unreviewed', force: 'unreviewed', 'claim-property': 'unreviewed',
    vale: 'unreviewed', log: 'unreviewed', witness: 'unreviewed',
  };
  const payload = await assertVerdictDownload(page, button, 0, expected, () => button.click());
  assert.equal(payload.tags.length, Object.keys(expected).length);
  const [added, removed, ...remaining] = await page.evaluate(() => window.downloadAnchors);
  assert.equal(added.action, 'added');
  assert.equal(added.name, verdictFilename);
  assert.match(added.href, /^blob:/);
  assert.deepEqual(removed, { ...added, action: 'removed' });
  assert.deepEqual(remaining, []);
  assert.equal(await downloadLinks.count(), 0);
}

async function keyboardReview(page, writes, _scenario, _catalog, _hold, { requests }) {
  await page.goto(base + '/?job=' + fixture.cache.job.id);
  const queue = page.getByRole('region', { name: 'Review queue' });
  const selection = queue.locator('#reviewQueueSelection strong');
  const progress = queue.getByRole('status');
  const exportButton = queue.getByRole('button', { name: 'Export verdicts', exact: true });
  const selected = label => selection.filter({ hasText: label }).waitFor();
  const reviewed = count => progress.filter({ hasText: count + ' of 4 reviewed' }).waitFor();
  const press = async (selector, direction) => {
    await tabTo(page, selector, direction);
    await page.keyboard.press('Enter');
  };
  let revision = 0;
  const verdicts = {};
  const save = async (selector, id, action, count) => {
    const response = await reviewWriteResponse(page, id, action, () => press(selector));
    assert.equal(response.status(), 200);
    const { review_export_revision: nextRevision } = await response.json();
    assert.equal(nextRevision, revision + 1);
    await reviewed(count);
    verdicts[id] = { swap: 'swapped', reject: 'rejected', confirm: 'confirmed' }[action];
    await assertVerdictDownload(page, exportButton, nextRevision, verdicts);
    revision = nextRevision;
  };

  await progress.filter({ hasText: '0 of 6 reviewed' }).waitFor();
  assert.equal(await exportButton.getAttribute('type'), 'button');
  assert.equal(await exportButton.getAttribute('href'), null);
  assert.equal(await queue.locator('.review-queue-header [href]').count(), 0);
  assert.equal(await exportButton.evaluate(el => el.closest('a')), null);
  await exportButton.click({ button: 'middle' });
  assert.equal(requests.filter(([, url]) => url === origin + '/review-export').length, 0);
  await tabTo(page, '#reviewLayerFilter');
  await page.keyboard.press('ArrowDown');
  await reviewed(0);
  await assertVerdictDownload(page, exportButton, revision, { force: 'unreviewed' });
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
  await save('#reviewQueueCurrent [data-review-candidate-id="annotations-force-1"]', 'force', 'swap', 1);
  await selected('Civil Rights Claim');
  assert.equal(await page.locator('#reviewQueueSelection').evaluate(el => el === document.activeElement), true);
  await press('#reviewNext');
  await selected('Documentary Evidence');
  assert.equal(await queue.locator('details').count(), 0);
  await save('#reviewQueueCurrent [data-review-action="reject"]', 'log', 'reject', 2);
  await selected('Documentary Evidence');
  await press('#reviewNext');
  await selected('Complaint');
  await save('#reviewQueueCurrent [data-review-action="confirm"]', 'complaint', 'confirm', 3);
  await selected('Complaint');
  await press('#reviewNext');
  await selected('Witness');
  await save('#reviewQueueCurrent [data-review-action="confirm"]', 'witness', 'confirm', 4);
  assert.equal(await queue.locator('progress').getAttribute('value'), '4');
  assert.deepEqual(writes, [['force', 'swap'], ['log', 'reject'], ['complaint', 'confirm'], ['witness', 'confirm']]);
  await tabTo(page, '#reviewExportButton', 'Shift+Tab');
  await assertVerdictDownload(page, exportButton, revision, verdicts, () => page.keyboard.press('Enter'));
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
  const swap = queue.getByRole('button', { name: 'Swap to Civil Rights Claim', exact: true });
  const selection = queue.locator('#reviewQueueSelection strong');
  const notice = page.locator('#reviewQueueMessage');
  await swap.focus();
  const conflict = await reviewWriteResponse(page, 'force', 'swap', () => page.keyboard.press('Enter'));
  assert.equal(conflict.status(), 409);
  await notice.filter({ hasText: /This tag changed:.*\(force\).*Review it again.*Current concept: Police Misconduct/ }).waitFor();
  await selection.filter({ hasText: /^Police Misconduct$/ }).waitFor();
  assert.equal(await queue.locator('details').evaluate(details => details.open), true);
  assert.equal(await swap.evaluate(button => document.activeElement === button), true);
  assert.deepEqual(writes, []);
  const saved = await reviewWriteResponse(page, 'force', 'swap', () => page.keyboard.press('Enter'));
  assert.equal(saved.status(), 200);
  const { review_export_revision: revision } = await saved.json();
  // The conflict snapshot already counted this tag as reviewed.
  await selection.filter({ hasText: /^Civil Rights Claim$/ }).waitFor();
  await queue.getByRole('status').filter({ hasText: '1 of 6 reviewed' }).waitFor();
  const exportButton = queue.getByRole('button', { name: 'Export verdicts', exact: true });
  await exportButton.waitFor();
  assert.equal(revision, 2);
  await assertVerdictDownload(page, exportButton, revision, { force: 'swapped' });
  assert.equal(await notice.textContent(), '');
  assert.equal(await notice.isVisible(), false);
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
  await page.locator('#reviewQueueMessage').filter({ hasText: /This tag changed:.*\(overlap\).*Review it again.*Current concept: Police Misconduct/ }).waitFor();
  assert.equal(await picker.inputValue(), 'overlap');
  assert.equal(await tooltip.locator('details').evaluate(details => details.open), true);
  assert.equal(await swap.evaluate(button => document.activeElement === button), true);
  await queue.locator('#reviewQueueSelection strong').filter({ hasText: 'Police Misconduct' }).waitFor();
  assert.deepEqual(attempts, ['/annotations/overlap/swap']);
  assert.deepEqual(writes, []);
  const retry = await reviewWriteResponse(page, 'overlap', 'swap', () => page.keyboard.press('Enter'));
  assert.equal(retry.status(), 200);
  await queue.locator('#reviewQueueSelection strong').filter({ hasText: /^Civil Rights Claim$/ }).waitFor();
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
  await page.locator('#reviewQueueMessage').filter({ hasText: /This tag changed/ }).waitFor();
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
    const button = queue.getByRole('button', { name: 'Export verdicts', exact: true });
    await assertVerdictDownload(page, button, 1, { force: 'confirmed' });
    await page.locator('#reviewQueueMessage').filter({ hasText: /Review it again/ }).waitFor();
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
  const confirm = queue.getByRole('button', { name: 'Confirm', exact: true });
  const refused = await reviewWriteResponse(page, 'force', 'confirm', () => confirm.click());
  assert.equal(refused.status(), 403);
  const notice = page.locator('#reviewQueueNotice');
  const refusal = 'Annotation access is required to save review changes.';
  await notice.getByRole('alert').filter({ hasText: refusal }).waitFor();
  await page.locator('#reviewSaveDialog').waitFor({ state: 'hidden' });
  assert.deepEqual(writes, []);
  const access = notice.getByRole('button', { name: 'Annotation access', exact: true });
  await access.waitFor();
  assert.equal(await access.isEnabled(), true);
  await tabTo(page, '#reviewQueueAccess', 'Shift+Tab');
  await page.keyboard.press('Enter');
  await page.locator('#propositionAnnotationTokenInput:focus').waitFor();
  assert.equal(await page.locator('#propositionAnnotationTokenHint').textContent(), refusal);
  assert.deepEqual(writes, []);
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
  const note = notes.locator('#detailFeedbackNote');
  const classSpan = page.locator('#annotatedText .annotation-span[data-ann-id="force"]').first();
  await classSpan.click();
  const down = notes.getByRole('button', { name: 'Thumbs down' });
  const rating = holdNextWrite(origin + '/feedback');
  await page.getByRole('tab', { name: 'Export', exact: true }).click();
  await down.click();
  await rating.entered;
  await assertSaving(page);
  rating.release();
  await page.locator('#reviewQueueMessage').filter({ hasText: /This tag changed.*force.*Review it again/ }).waitFor();
  await notes.locator('[data-feedback-rating="down"]:focus').waitFor();
  assert.equal(await note.inputValue(), 'Updated elsewhere');
  await page.getByRole('tab', { name: 'Annotated Text', exact: true }).click();
  await queue.getByRole('button', { name: 'Export verdicts', exact: true }).waitFor();

  await note.fill('Explicit note');
  await notes.locator('#reviewUnsavedNote').waitFor();
  const confirm = holdNextWrite(origin + '/annotations/force/confirm');
  await queue.getByRole('button', { name: 'Confirm', exact: true }).click();
  await confirm.entered;
  await assertSaving(page);
  assert.equal(await note.inputValue(), 'Explicit note');
  assert.deepEqual(writes, []);
  confirm.release();
  await queue.locator('#reviewQueueSelection').getByText('Confirmed', { exact: true }).waitFor();
  await notes.locator('#reviewUnsavedNote').waitFor();
  assert.equal(await note.inputValue(), 'Explicit note');
  assert.deepEqual(writes, [['force', 'confirm', 1]]);

  const next = queue.getByRole('button', { name: 'Next tag' });
  await next.click();
  const prompt = page.getByRole('dialog', { name: 'Unsaved note' });
  await prompt.locator('button[value="cancel"]:focus').waitFor();
  await page.keyboard.press('Escape');
  await prompt.waitFor({ state: 'hidden' });
  assert.equal(await next.evaluate(button => button === document.activeElement), true);
  const heldNote = holdNextWrite(origin + '/feedback');
  await note.focus();
  await page.keyboard.press('Control+Enter');
  await heldNote.entered;
  await assertSaving(page);
  heldNote.release();
  await notes.locator('#reviewUnsavedNote').waitFor({ state: 'hidden' });
  assert.equal(await note.inputValue(), 'Explicit note');
  assert.deepEqual(writes, [['force', 'confirm', 1], ['force', 'note', 'Explicit note']]);

  await queue.getByRole('button', { name: 'Swap to Civil Rights Claim' }).click();
  await classSpan.and(page.locator('[data-label="Civil Rights Claim"]')).waitFor();
  await notes.getByRole('button', { name: 'Thumbs up', pressed: false }).waitFor();
  assert.equal(await note.inputValue(), '');
  await page.locator('#annotatedText .individual-span[data-ind-id="vale"]').click();
  await page.locator('#detailInfo').getByText('Detail for Excessive Force Claim', { exact: true }).waitFor();
  assert.equal(await notes.getByRole('button', { name: 'Thumbs up' }).count(), 0);
  assert.equal(await note.count(), 0);
  assert.deepEqual(writes, [['force', 'confirm', 1], ['force', 'note', 'Explicit note'], ['force', 'swap', 2]]);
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
  await queue.locator('#reviewQueueSelection').getByText('Swapped', { exact: true }).waitFor();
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
  await queue.locator('#reviewQueueSelection').getByText('Swapped', { exact: true }).waitFor();
  assert.equal(await page.locator('#reviewQueueMessage').isVisible(), false);
  await card.waitFor();
  await queue.locator('#reviewQueueSelection:focus').getByText(promoted, { exact: true }).waitFor();
  assert.deepEqual(attempts, [`/${layer}/${id}/swap`]);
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
  await page.locator('#reviewExportButton').waitFor({ state: 'hidden' });
  await page.getByRole('tab', { name: 'Export', exact: true }).click();
  const tab = page.getByRole('tabpanel', { name: 'Export' });
  await tab.getByRole('status').filter({ hasText: /^Re-import this review set$/ }).waitFor();
  assert.equal(await tab.getByRole('button').count(), 0);
  assert.equal(await tab.getByRole('checkbox').count(), 0);
  assert.deepEqual(writes, []);
}

const modalControls = [
  '#reviewQueueCurrent button[data-review-action="confirm"]',
  '#reviewQueueCurrent button[data-review-action="reject"]',
  '#reviewQueueCurrent button[data-review-action="promote"]',
  '#reviewQueueCurrent summary',
  '#reviewPrevious', '#reviewNext', '#reviewLayerFilter', '#reviewExportButton',
  '#reviewSetLinks a', '#tabbtn-export', '#exportButtons button.export-btn', '#exportIncludeDismissed',
  '#annotatedText .annotation-span', '#annotatedText .property-span', '#annotatedText .individual-span',
];

async function assertSaving(page) {
  await page.getByRole('dialog', { name: 'Saving…' }).waitFor();
  await assertVerdictBlocked(page.locator('#reviewExportButton'));
}

async function assertVerdictBlocked(button) {
  assert.equal(await button.getAttribute('aria-disabled'), 'true');
  assert.equal(await button.getAttribute('href'), null);
}

// Opening a tag opens the detail panel, which narrows the text column. A press
// that starts right away must still end on the same button.
async function pressWhilePanelOpens(page, writes) {
  await page.goto(base + '/?job=' + fixture.cache.job.id);
  const queue = page.locator('#reviewQueue');
  await queue.getByRole('button', { name: 'Confirm', exact: true }).waitFor();
  assert.equal(await page.locator('main.detail-hidden').count(), 1);
  const point = await page.evaluate(() => {
    document.querySelector('#annotatedText [data-ann-id="force"]')
      .dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
    const { x, y, width, height } = document.querySelector('#reviewQueueCurrent [data-review-action="confirm"]').getBoundingClientRect();
    return [x + width / 2, y + height / 2];
  });
  assert.equal(await page.locator('main.detail-hidden').count(), 0);
  await page.mouse.move(...point);
  await page.mouse.down();
  await page.waitForTimeout(400);
  await page.mouse.up();
  await queue.locator('#reviewQueueSelection').getByText('Confirmed', { exact: true }).waitFor({ timeout: 5000 });
  assert.deepEqual(writes, [['force', 'confirm']]);
}

async function exportTiming(page, writes, scenario, _releaseCatalog, _holdNextWrite, { holdRequest, requests }) {
  const [layer, id, label, status] = exportLayers[scenario];
  const endpoint = `${origin}/${layer}/${id}/reject`;
  await page.goto(base + '/?job=' + fixture.cache.job.id);
  const queue = page.locator('#reviewQueue');
  const selection = queue.locator('#reviewQueueSelection');
  const selectedLabel = selection.locator('.chip-label').filter({ hasText: new RegExp('^' + label + '$') });
  const verdictButton = queue.locator('#reviewExportButton');
  const reject = queue.getByRole('button', { name: 'Reject', exact: true });
  const regular = page.locator(`#exportButtons button[onclick="exportFormat('json', '.json')"]`);
  const target = { annotations: 'ann', properties: 'prop', individuals: 'ind' }[layer];
  const source = page.locator(`#annotatedText [data-${target}-id="${id}"]`).first();
  const open = () => layer === 'annotations' ? source.press('Enter') : source.click();
  await open();
  await selectedLabel.waitFor();
  await queue.getByRole('button', { name: 'Confirm', exact: true }).click();
  await selection.getByText('Confirmed', { exact: true }).waitFor();
  await open();
  const overlap = page.locator(layer === 'individuals' ? '#tooltip .multi-pill' : '#tooltip select').last();
  await overlap.waitFor();

  await page.locator('#reviewSetLinks a').first().waitFor();
  if (layer === 'annotations') await page.locator('#detailFeedbackNote').waitFor();
  const held = holdRequest(endpoint, { status });
  await reject.click();
  await held.entered;
  await assertSaving(page);
  for (const selector of modalControls) {
    const control = page.locator(selector).first();
    assert.equal(await control.getAttribute('aria-disabled'), 'true', selector);
  }
  assert.equal(await overlap.getAttribute('aria-disabled'), 'true');
  if (layer === 'annotations') {
    for (const selector of ['#detailFeedbackNote', '#reviewSaveNote', '[data-feedback-rating="down"]']) {
      assert.equal(await page.locator(selector).getAttribute('aria-disabled'), 'true');
    }
  }
  const rejectedRequests = requests.filter(([method, path]) => method === 'POST' && path === endpoint).length;
  await page.evaluate(() => {
    document.getElementById('reviewNext').click();
    document.getElementById('reviewPrevious').click();
    document.getElementById('reviewExportButton').click();
    document.querySelector('#reviewSetLinks a').click();
    document.getElementById('tabbtn-export').click();
    document.querySelector('#exportButtons .export-btn').click();
    document.querySelector('#tooltip .multi-pill:last-child')?.click();
    const picker = document.querySelector('#tooltip select');
    if (picker) {
      picker.value = picker.options[1].value;
      picker.dispatchEvent(new Event('change', { bubbles: true }));
    }
    document.querySelector('#reviewQueueCurrent [data-review-action="reject"]').click();
  });
  assert.deepEqual(requests.filter(([, path]) => /\/(review-export|export)$/.test(path)), []);
  assert.equal(page.url(), base + '/?job=' + fixture.cache.job.id);
  assert.equal(requests.filter(([method, path]) => method === 'POST' && path === endpoint).length, rejectedRequests);
  await page.locator(`#reviewQueueCurrent [data-review-tag="${id}"]`).waitFor({ state: 'attached' });
  held.release();
  await page.locator('#reviewQueueMessage').filter({ hasText: status === 403 ? /Annotation access is required/ : /Your change was not saved/ }).waitFor();
  await selection.getByText('Confirmed', { exact: true }).waitFor();
  assert.deepEqual(writes, [[id, 'confirm']]);

  const heldSuccess = holdRequest(endpoint);
  await reject.click();
  await heldSuccess.entered;
  await assertSaving(page);
  heldSuccess.release();
  await selection.getByText('Rejected', { exact: true }).waitFor();
  await selectedLabel.waitFor();
  assert.deepEqual(writes, [[id, 'confirm'], [id, 'reject']]);
  await assertVerdictDownload(page, verdictButton, 2, { [id]: 'rejected', 'other-force': 'confirmed' },
    () => verdictButton.click());
  await page.getByRole('tab', { name: 'Export', exact: true }).click();
  assert.equal(await page.locator('#exportButtons [href], #exportButtons a').count(), 0);
  assert.equal(await page.locator('#exportButtons .export-btn:not(button[type="button"])').count(), 0);
  const exported = await assertRegularDownload(page, regular, 2);
  assert.ok(exported[layer].length > 0);
  assert.equal(exported[layer].some(tag => tag.id === id), false);

  await page.getByRole('tab', { name: 'Annotated Text', exact: true }).click();
  const restore = queue.getByRole('button', { name: 'Restore', exact: true });
  const heldRestore = holdRequest(endpoint.replace(/reject$/, 'restore'));
  await restore.click();
  await heldRestore.entered;
  await assertSaving(page);
  assert.equal(await queue.locator('[data-review-action="restore"]').getAttribute('aria-disabled'), 'true');
  heldRestore.release();
  await selection.getByText('Unreviewed', { exact: true }).waitFor();
}

async function rapidDoubleClick(page, writes, _scenario, _releaseCatalog, holdNextWrite, { requests }) {
  await page.goto(base + '/?job=' + fixture.cache.job.id);
  const endpoint = origin + '/annotations/force/reject';
  const held = holdNextWrite(endpoint);
  await page.locator('#reviewQueueCurrent [data-review-action="reject"]').evaluate(button => {
    button.click();
    button.click();
  });
  await held.entered;
  await assertSaving(page);
  held.release();
  await page.locator('#reviewQueueSelection').getByText('Rejected', { exact: true }).waitFor();
  assert.deepEqual(writes, [['force', 'reject']]);
  assert.equal(requests.filter(([method, path]) => method === 'POST' && path === endpoint).length, 1);
}

const cancelPath = /\/review-operations\/[^/]+\/cancel$/;
const reviewJobUrl = base + '/?job=' + fixture.cache.job.id;
const rejectSelector = '#reviewQueueCurrent [data-review-action="reject"]';
const exportNotice = 'This review set changed. The page was refreshed.';
const discardedExportNotice = 'Export discarded. The review changed.';

async function useShortWriteTimeout(page) {
  await page.addInitScript(() => {
    const timeout = AbortSignal.timeout.bind(AbortSignal);
    let first = true;
    AbortSignal.timeout = ms => {
      const result = timeout(first ? 1500 : ms);
      first = false;
      return result;
    };
  });
}

async function writeRecovery(page, writes, scenario, _releaseCatalog, _holdNextWrite, { holdRequest, requests }) {
  const { timeout, afterCommit, status, error, cancelStatus } = recoveryScenarios[scenario];
  if (timeout) await useShortWriteTimeout(page);
  await page.goto(reviewJobUrl);
  const endpoint = origin + '/annotations/force/reject';
  const held = holdRequest(endpoint, { afterCommit, status, error });
  const cancel = holdRequest(cancelPath, { status: cancelStatus });
  await page.locator(rejectSelector).click();
  await held.entered;
  if (!timeout) held.release();
  try {
    await cancel.entered;
    await assertSaving(page);
    cancel.release();
    if (cancelStatus) {
      const lost = page.getByRole('dialog', { name: 'Connection lost — Reload' });
      await lost.getByRole('button', { name: 'Reload', exact: true }).waitFor();
      assert.equal(await lost.getByRole('button').count(), 1);
      await page.keyboard.press('Escape');
      await lost.waitFor();
      await assertVerdictBlocked(page.locator('#reviewExportButton'));
      await lost.getByRole('button', { name: 'Reload' }).click();
    } else {
      await page.locator('#reviewQueueMessage').filter({ hasText: afterCommit ? /^Your change was saved\.$/ : /^Your change was not saved\.$/ }).waitFor();
    }
    await page.locator('#reviewQueueSelection').getByText(afterCommit ? 'Rejected' : 'Unreviewed', { exact: true }).waitFor();
    await page.locator('#reviewQueue').getByRole('button', { name: 'Export verdicts', exact: true }).waitFor();
    assert.deepEqual(writes, afterCommit ? [['force', 'reject']] : []);
    assert.equal(requests.filter(([method, path]) => method === 'POST' && path === endpoint).length, 1);
    if (timeout && !afterCommit) {
      held.release();
      assert.equal((await held.finished).status, 409);
      assert.deepEqual(writes, []);
    }
  } finally {
    held.release();
    cancel.release();
  }
}

async function cancelWinsAcrossPages(page, writes, _scenario, _catalog, _hold, { holdRequest, openPeer }) {
  const peer = await openPeer();
  await useShortWriteTimeout(page);
  await Promise.all([page.goto(reviewJobUrl), peer.goto(reviewJobUrl)]);
  await peer.locator('#reviewQueueSelection').getByText('Unreviewed', { exact: true }).waitFor();
  const write = holdRequest(origin + '/annotations/force/reject');
  const cancel = holdRequest(cancelPath);
  try {
    await page.locator(rejectSelector).click();
    await write.entered;
    await cancel.entered;
    await assertSaving(page);
    cancel.release();
    await page.locator('#reviewQueueMessage').filter({ hasText: 'Your change was not saved.' }).waitFor();
    write.release();
    assert.equal((await write.finished).status, 409);
    assert.deepEqual(writes, []);
    for (const view of [page, peer]) {
      const verdictButton = view.locator('#reviewExportButton');
      await view.locator('#reviewQueueSelection').getByText('Unreviewed', { exact: true }).waitFor();
      await assertVerdictDownload(view, verdictButton, 0, { force: 'unreviewed' }, () => verdictButton.click());
    }
  } finally {
    cancel.release();
    write.release();
    await peer.close();
  }
}

async function staleExportAcrossPages(page, writes, _scenario, _catalog, _hold, { openPeer }) {
  const peer = await openPeer();
  await Promise.all([page.goto(reviewJobUrl), peer.goto(reviewJobUrl)]);
  try {
    await peer.locator('#reviewQueueSelection').getByText('Unreviewed', { exact: true }).waitFor();
    await page.locator(rejectSelector).click();
    await page.locator('#reviewQueueSelection').getByText('Rejected', { exact: true }).waitFor();
    let downloads = 0;
    peer.on('download', () => downloads++);
    const stale = peer.waitForResponse(response => response.url().includes('/export?') && response.status() === 409);
    await peer.getByRole('tab', { name: 'Export', exact: true }).click();
    await peer.locator('#exportButtons button.export-btn').first().click();
    await stale;
    await peer.locator('#reviewQueueMessage').filter({ hasText: exportNotice }).waitFor();
    assert.equal(downloads, 0);
    const payload = await assertRegularDownload(peer, peer.locator('#exportButtons button.export-btn').first(), 1);
    assert.equal(payload.annotations.some(tag => tag.id === 'force'), false);
    assert.deepEqual(writes, [['force', 'reject']]);
  } finally {
    await peer.close();
  }
}

const heldExportScenarios = { heldVerdictAcrossRefresh: true, heldRegularAcrossRefresh: false };

async function heldExportAcrossRefresh(page, writes, scenario, _catalog, _hold, { holdRequest, openPeer, requests }) {
  const verdict = heldExportScenarios[scenario];
  const path = origin + (verdict ? '/review-export' : '/export');
  const peer = await openPeer();
  await Promise.all([page.goto(reviewJobUrl), peer.goto(reviewJobUrl)]);
  await page.locator('#reviewQueueSelection').getByText('Unreviewed', { exact: true }).waitFor();
  if (!verdict) await page.getByRole('tab', { name: 'Export', exact: true }).click();
  const verdictButton = page.locator('#reviewExportButton');
  const control = verdict ? verdictButton : page.locator(`#exportButtons button[onclick="exportFormat('json', '.json')"]`);
  const held = holdRequest(path, { method: 'GET', afterCommit: true });
  let downloads = 0;
  page.on('download', () => downloads++);
  try {
    await control.click();
    await held.entered;
    await assertVerdictBlocked(verdictButton);
    await page.evaluate(async () => {
      await saveTagReview(accumulatedAnnotations.find(tag => tag.id === 'force'), 'reject');
      await exportFormat('json', '.json');
      window.exportSignal = reviewExports.signal;
    });
    assert.equal(requests.filter(([, url]) => url === path).length, 1);
    assert.deepEqual(writes, []);

    await peer.locator(rejectSelector).click();
    await peer.locator('#reviewQueueSelection').getByText('Rejected', { exact: true }).waitFor();
    await page.evaluate(async () => {
      applyReviewSnapshot(currentJob, await fetchReviewSnapshot(currentJobId));
    });
    assert.equal(await page.evaluate(() => window.exportSignal.aborted), true);
    await page.locator('#reviewQueueMessage').filter({ hasText: discardedExportNotice }).waitFor();
    held.release();
    const old = await held.finished;
    assert.equal(verdict ? old.json.exported_revision : old.headers['X-Review-Export-Revision'], verdict ? 0 : '0');
    assert.equal(downloads, 0);

    await page.getByRole('tab', { name: 'Annotated Text', exact: true }).click();
    await page.locator('#reviewQueueSelection').getByText('Rejected', { exact: true }).waitFor();
    assert.equal(await verdictButton.isEnabled(), true);
    assert.equal(await page.evaluate(() => currentJob.review_export_revision), 1);
    if (!verdict) await page.getByRole('tab', { name: 'Export', exact: true }).click();
    if (verdict) {
      await assertVerdictDownload(page, control, 1, { force: 'rejected' }, () => control.click());
    } else {
      const payload = await assertRegularDownload(page, control, 1);
      assert.equal(payload.annotations.some(tag => tag.id === 'force'), false);
    }
    assert.equal(downloads, 1);
    assert.deepEqual(writes, [['force', 'reject']]);
  } finally {
    held.release();
    await peer.close();
  }
}

const stoppedExportScenarios = {
  cancelledVerdictExport: 'Export cancelled',
  timedOutRegularExport: 'Export timed out',
};

async function stoppedExport(page, writes, scenario, _catalog, _hold, { holdRequest }) {
  const timedOut = scenario === 'timedOutRegularExport';
  if (timedOut) {
    await page.addInitScript(() => {
      const schedule = window.setTimeout.bind(window);
      window.setTimeout = (callback, ms, ...args) => {
        if (ms === 30000) window.expireReviewExport = callback;
        return schedule(callback, ms, ...args);
      };
    });
  }
  await page.goto(reviewJobUrl);
  await page.locator('#reviewQueueSelection').getByText('Unreviewed', { exact: true }).waitFor();
  if (timedOut) await page.getByRole('tab', { name: 'Export', exact: true }).click();
  const control = timedOut ? page.locator('#exportButtons button.export-btn').first()
    : page.getByRole('button', { name: 'Export verdicts', exact: true });
  const cancel = page.getByRole('button', { name: 'Cancel export', exact: true });
  const path = origin + (timedOut ? '/export' : '/review-export');
  const held = holdRequest(path, { method: 'GET', afterCommit: true });
  let downloads = 0;
  page.on('download', () => downloads++);
  try {
    await control.click();
    await held.entered;
    await cancel.waitFor();
    assert.equal(await page.evaluate(() => reviewBusy()), true);
    await page.evaluate(() => { window.stoppedExportSignal = reviewExports.signal; });
    if (timedOut) await page.evaluate(() => window.expireReviewExport());
    else await cancel.click();
    assert.equal(await page.evaluate(() => window.stoppedExportSignal.aborted), true);
    const message = page.locator('#reviewQueueMessage').filter({ hasText: stoppedExportScenarios[scenario] });
    await message.waitFor();
    assert.equal(await message.textContent(), stoppedExportScenarios[scenario]);
    await cancel.waitFor({ state: 'hidden' });
    assert.equal(await page.evaluate(() => reviewBusy()), false);
    if (timedOut) await page.getByRole('tab', { name: 'Annotated Text', exact: true }).click();
    await page.locator(rejectSelector).click();
    await page.locator('#reviewQueueSelection').getByText('Rejected', { exact: true }).waitFor();
    held.release();
    assert.equal((await held.finished).json !== undefined, true);
    assert.equal(downloads, 0);
    assert.deepEqual(writes, [['force', 'reject']]);
    if (timedOut) {
      await page.getByRole('tab', { name: 'Export', exact: true }).click();
      const payload = await assertRegularDownload(page, control, 1);
      assert.equal(payload.annotations.some(tag => tag.id === 'force'), false);
    } else {
      await assertVerdictDownload(page, control, 1, { force: 'rejected' }, () => control.click());
    }
    assert.equal(downloads, 1);
  } finally {
    held.release();
  }
}

async function settlementRefreshRetry(page, writes, scenario, _catalog, _hold, { holdRequest, requests }) {
  const reload = scenario === 'reloadSettlementRefreshRetry';
  if (!reload) await useShortWriteTimeout(page);
  await page.goto(reviewJobUrl);
  const write = holdRequest(origin + '/annotations/force/reject', { afterCommit: true });
  const snapshot = holdRequest(origin, { method: 'GET', status: 503 });
  const retry = holdRequest(origin, { method: 'GET', afterCommit: true });
  const verdictButton = page.locator('#reviewExportButton');
  const refresh = page.getByRole('button', { name: 'Refresh', exact: true });
  const notice = page.locator('#reviewQueueMessage');
  try {
    await page.locator(rejectSelector).click();
    await write.entered;
    if (reload) {
      const dialog = page.waitForEvent('dialog').then(async dialog => {
        assert.equal(dialog.type(), 'beforeunload');
        await dialog.accept();
      });
      await Promise.all([dialog, page.reload({ waitUntil: 'domcontentloaded' })]);
    }
    await snapshot.entered;
    await notice.filter({ hasText: /^Your change was saved\.$/ }).waitFor();
    await page.locator('#reviewSaveDialog').waitFor({ state: 'hidden' });
    assert.equal(await page.evaluate(() => pendingReviewOperation()), null);
    await assertVerdictBlocked(verdictButton);
    snapshot.release();
    await refresh.waitFor();
    await notice.filter({ hasText: /^Your change was saved\. Review could not be refreshed\.$/ }).waitFor();
    await page.evaluate(async () => {
      await exportFormat('json', '.json');
      const tag = accumulatedAnnotations.find(tag => tag.id === 'force');
      await saveTagReview(tag, 'reject');
    });
    await refresh.click();
    await retry.entered;
    assert.equal(await refresh.isVisible(), false);
    await assertVerdictBlocked(verdictButton);
    retry.release();
    if (reload) await page.locator('#annotatedText [data-ann-id="force"]').first().click();
    await page.locator('#reviewQueueSelection').getByText('Rejected', { exact: true }).waitFor();
    assert.equal(await verdictButton.isEnabled(), true);
    assert.equal(await page.evaluate(() => currentJob.review_export_revision), 1);
    await notice.filter({ hasText: /^Your change was saved\.$/ }).waitFor();
    assert.equal(requests.filter(([, url]) => cancelPath.test(url)).length, 1);
    assert.equal(requests.filter(([, url]) => [origin + '/export', origin + '/review-export'].includes(url)).length, 0);
    assert.deepEqual(writes, [['force', 'reject']]);
  } finally {
    write.release();
    snapshot.release();
    retry.release();
  }
}

async function transitionAndToggleGate(page, writes, _scenario, _catalog, _hold, { holdRequest, requests }) {
  await page.goto(reviewJobUrl);
  await page.locator(rejectSelector).waitFor();
  const patch = holdRequest(origin + '/post-job', { method: 'PATCH' });
  await page.evaluate(() => { onPostJobToggle('review', true); });
  await patch.entered;
  try {
    await assertSaving(page);
    await page.evaluate(() => {
      const tag = accumulatedAnnotations.find(tag => tag.id === 'force');
      saveTagReview(tag, 'reject');
      setReviewQueueTag('annotations', 'complaint');
      exportFormat('json', '.json');
      downloadExport(API + '/enrich/' + currentJobId + '/review-export', 'probe.json');
      loadDemoExemplar('rich_motion');
      clearAll();
      openNewEnrichment();
      history.pushState(null, '', '?demo=rich_motion');
      window.dispatchEvent(new PopStateEvent('popstate'));
    });
    assert.equal(page.url(), reviewJobUrl);
    assert.deepEqual(writes, []);
    assert.equal(requests.filter(([, url]) => /\/(reject|export|review-export)$/.test(url)).length, 0);
  } finally {
    patch.release();
  }
  await page.locator('#reviewSaveDialog').waitFor({ state: 'hidden' });
  const demo = holdRequest('/static/demos/rich_motion.json', { method: 'GET' });
  await page.evaluate(() => { loadDemoExemplar('rich_motion'); });
  await demo.entered;
  await page.evaluate(() => saveTagReview(accumulatedAnnotations[0], 'reject'));
  assert.deepEqual(writes, []);
  demo.release();
  await page.locator('#reviewQueue').waitFor({ state: 'hidden' });
}

async function reloadDuringWrite(page, writes, _scenario, _releaseCatalog, _holdNextWrite, { holdRequest }) {
  await page.goto(base + '/?job=' + fixture.cache.job.id);
  const held = holdRequest(origin + '/annotations/force/confirm', { afterCommit: true });
  const cancel = holdRequest(cancelPath);
  await page.locator('#reviewQueueCurrent [data-review-action="confirm"]').click();
  await held.entered;
  await assertSaving(page);
  const dialog = page.waitForEvent('dialog').then(async dialog => {
    assert.equal(dialog.type(), 'beforeunload');
    await dialog.accept();
  });
  try {
    const reload = page.reload({ waitUntil: 'domcontentloaded' });
    await dialog;
    await cancel.entered;
    await assertSaving(page);
    await assertVerdictBlocked(page.locator('#reviewExportButton'));
    cancel.release();
    await reload;
    await page.locator('#reviewQueueProgress').filter({ hasText: /^1 of 6 reviewed$/ }).waitFor();
    await page.locator('#annotatedText [data-ann-id="force"]').first().click();
    await page.locator('#reviewQueueSelection').getByText('Confirmed', { exact: true }).waitFor();
    assert.deepEqual(writes, [['force', 'confirm']]);
  } finally {
    held.release();
    cancel.release();
  }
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
  await queue.getByRole('button', { name: 'Next tag' }).click();
  const prompt = page.getByRole('dialog', { name: 'Unsaved note' });
  await prompt.getByRole('button', { name: 'Save note' }).click();
  await page.locator('#reviewUnsavedNote').waitFor({ state: 'hidden' });
  await expectNote('Unsaved candidate note');
  assert.equal(await queue.locator('#reviewQueueCurrent [data-review-tag]').getAttribute('data-review-tag'), 'force');
  await note.fill('Discard this draft');
  await queue.getByRole('button', { name: 'Next tag' }).click();
  await prompt.getByRole('button', { name: 'Discard note' }).click();
  await queue.locator('#reviewQueueSelection').getByText('Claims', { exact: true }).waitFor();
  assert.deepEqual(writes, [['force', 'confirm'], ['force', 'swap'], ['force', 'swap'], ['force', 'note', 'Unsaved candidate note']]);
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
  pressWhilePanelOpens,
  classExportTiming: exportTiming, propertyExportTiming: exportTiming, individualExportTiming: exportTiming,
  staleOrdinaryControls, rapidDoubleClick, reloadDuringWrite, cancelWinsAcrossPages, staleExportAcrossPages, transitionAndToggleGate,
  verdictDownloadCleanup, heldVerdictAcrossRefresh: heldExportAcrossRefresh, heldRegularAcrossRefresh: heldExportAcrossRefresh,
  cancelledVerdictExport: stoppedExport, timedOutRegularExport: stoppedExport,
  settlementRefreshRetry, reloadSettlementRefreshRetry: settlementRefreshRetry,
  networkFailure: writeRecovery, timeoutSaved: writeRecovery, timeoutUnsaved: writeRecovery, recoveryFailure: writeRecovery,
};

const section = (html, start, end) => {
  const offset = html.indexOf(start);
  const limit = html.indexOf(end, offset);
  assert.ok(offset >= 0 && limit > offset, start);
  return html.slice(offset, limit);
};

function queueSetup(html, job, extensions = {}) {
  const nodes = new Map();
  let captureClick;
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
    AbortSignal, AbortController, URL, setTimeout, clearTimeout,
    crypto: { randomUUID },
    sessionStorage: (() => {
      const values = new Map();
      return {
        getItem: key => values.get(key),
        setItem: (key, value) => values.set(key, value),
        removeItem: key => values.delete(key),
      };
    })(),
    location: { href: base + '/?job=' + job.id },
    URLSearchParams,
    MutationObserver: class { observe() {} disconnect() {} },
    renderExportButtons() {},
    ...extensions,
    escapeHtml: String,
    escapeAttr: String,
    API: base,
    document: {
      body: {},
      addEventListener(type, listener, capture) {
        if (type === 'click' && capture) captureClick = listener;
      },
      querySelectorAll: () => [],
      getElementById(id) {
        if (!nodes.has(id)) nodes.set(id, {
          id,
          dataset: {},
          addEventListener(event, handler) { this[event] = handler; },
          showModal() { this.open = true; },
          close() { this.open = false; this.onclose?.(); },
          getAttribute(name) { return this[name] ?? null; },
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
  const code = section(html, 'function primaryIndividualClass(', 'function showTooltip(')
    + section(html, 'function spanIds(', 'function annotationSpanForId(');
  vm.runInContext(section(html, 'let reviewTransition', 'function dismissOrdinaryJobControls')
    + code + '\nfunction renderResults() { renderReviewQueue(); }\nrenderReviewQueue();', rendered);
  let beforeUnload;
  rendered.window.addEventListener = (type, listener) => { if (type === 'beforeunload') beforeUnload = listener; };
  vm.runInContext(`const propositionSaveQueues = new Map(), propositionDraft = null;
    const activePropositionCardIsDirty = () => false;`
    + section(html, "window.addEventListener('beforeunload'", "document.addEventListener('keydown', event => {"), rendered);
  return { nodes, rendered, clickUnblocked(target) {
    const event = {
      target, defaultPrevented: false,
      preventDefault() { this.defaultPrevented = true; },
      stopImmediatePropagation() {},
    };
    captureClick(event);
    return !event.defaultPrevented;
  }, unloadBlocked() {
    let prevented = false;
    beforeUnload({ preventDefault() { prevented = true; } });
    return prevented;
  } };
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
  return async (url, { method, body, signal } = {}) => {
    const response = request(new URL(url).pathname + new URL(url).search, method, body ? JSON.parse(body) : null);
    let abort;
    const canceled = new Promise((_, reject) => {
      abort = () => reject(signal.reason);
      signal?.addEventListener('abort', abort, { once: true });
    });
    try {
      const reply = await Promise.race([response, canceled]);
      if (reply.error) throw new TypeError(reply.error);
      const status = reply.status ?? 200;
      return {
        status, ok: status < 400, json: async () => reply.json,
        headers: new Headers(reply.headers),
        blob: async () => new Blob([JSON.stringify(reply.json)]),
      };
    } finally {
      signal?.removeEventListener('abort', abort);
    }
  };
}

function queueWriteSetup(html, job, fetch, extra = {}) {
  return queueSetup(html, structuredClone(job), {
    fetch,
    _currentDetailAnnId: null, _currentDetailIndividual: null, _currentDetailCandidateId: null, _currentDetailIriHash: null,
    _feedbackCache: {}, _noteCache: {}, _dismissedCache: {},
    _seedFeedbackCaches() {}, _seedDismissedCache() {},
    _rerenderAnnotatedTextNow() {}, renderConceptsList() {},
    renderPropertiesTab() {}, renderIndividualsTab() {}, annotationSpanForId: () => null,
    ...extra,
  });
}

async function checkExportSetup(html, job, request, scenario, { holdNextWrite, readExport }) {
  const [layer, id, label, status] = exportLayers[scenario];
  const { nodes, rendered } = queueWriteSetup(html, job, fetchFixture(request));
  const run = code => vm.runInContext(code, rendered);
  const path = `${origin}/${layer}/${id}/reject`;
  const button = nodes.get('reviewExportButton');
  const card = nodes.get('reviewQueueCurrent');
  const regular = revision => origin + '/export?format=json&revision=' + revision;
  const escapeLabel = new RegExp('chip-label">' + label + '</strong>');
  Object.assign(rendered, { layer, id });
  run('setReviewQueueTag(layer, id)');
  const save = action => run(`saveTagReview(currentJob.result[layer].find(tag => tag.id === id), "${action}", undefined, layer)`);
  await save('confirm');
  assert.match(card.innerHTML, /Confirmed/);
  assert.match(card.innerHTML, escapeLabel);
  const verdictUrl = revision => base + origin + '/review-export?revision=' + revision;
  assert.equal(button.getAttribute('href'), null);
  assert.equal(button.getAttribute('aria-disabled'), 'false');
  assert.equal(rendered.currentJob.review_export_revision, 1);

  if (!readExport) {
    const hold = await holdNextWrite(path, status);
    const failed = save('reject');
    assert.equal(button.getAttribute('aria-disabled'), 'true');
    assert.equal(nodes.get('reviewSaveDialog').open, true);
    await hold.entered;
    run('stepReviewQueue(1); stepReviewQueue(-1)');
    assert.match(card.innerHTML, escapeLabel);
    hold.release();
    await failed;
    assert.match(card.innerHTML, escapeLabel);
    assert.match(card.innerHTML, /Confirmed/);
    assert.match(nodes.get('reviewQueueMessage').textContent, /Annotation access is required|Your change was not saved/);
    assert.equal(button.getAttribute('aria-disabled'), 'false');
    assert.equal(rendered.currentJob.review_export_revision, 1);
  }

  const hold = await holdNextWrite(path);
  const saved = save('reject');
  assert.equal(button.getAttribute('href'), null);
  assert.equal(button.getAttribute('aria-disabled'), 'true');
  await hold.entered;
  const before = readExport && await readExport(verdictUrl(1));
  const regularBefore = readExport && await readExport(base + regular(1));
  run('stepReviewQueue(1)');
  assert.match(card.innerHTML, escapeLabel);
  await hold.release();
  await saved;
  assert.equal(button.getAttribute('aria-disabled'), 'false');
  assert.equal(rendered.currentJob.review_export_revision, 2);
  assert.match(card.innerHTML, escapeLabel);
  assert.match(card.innerHTML, /Rejected/);
  if (readExport) {
    const row = snapshot => snapshot.tags.find(tag => tag.tag_id === id);
    const after = await readExport(verdictUrl(2));
    const regularAfter = await readExport(base + regular(2));
    const exportedTag = tag => tag.id === id || (layer === 'annotations' && tag.span.text ===
      job.result[layer].find(tag => tag.id === id).span.text);
    assert.equal(row(before).reviewer_verdict, 'confirmed');
    assert.equal(row(after).reviewer_verdict, 'rejected');
    assert.equal(row(after).review_revision, row(before).review_revision + 1);
    assert.equal(after.exported_revision, before.exported_revision + 1);
    assert.ok(regularBefore[layer].some(exportedTag));
    assert.ok(!regularAfter[layer].some(exportedTag));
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
  assert.match(html, /window.addEventListener\('popstate', navigateWorkspaceHistory\)/);
  assert.match(section(html, 'function navigateWorkspaceHistory(', '// Health Check'), /dismissOrdinaryJobControls\(\)/);
  run('setCurrentJobId(review.id); currentJob = review;');
  assert.equal(classes.has('visible'), false);
  assert.equal(toast.isConnected, false);
  confirmRemove();
  await run('Promise.all([applyCascadeSelections(), cascadePromote("old", "new", ["tag"], currentJob), bulkDismiss("old")])');
  assert.deepEqual(attempts, [`/enrich/${demo.jobId}/annotations/${annotation.id}/reject`]);
  assert.deepEqual(writes, [[annotation.id, 'reject']]);
}

async function checkFeedbackSetup(html, job, request, writes, scenario) {
  const tag = job.result.annotations.find(tag => tag.id === 'force');
  const button = { dataset: { feedbackRating: 'down' }, addEventListener(event, handler) { this[event] = handler; } };
  const note = { value: '', addEventListener(event, handler) { this[event] = handler; } };
  const { nodes, rendered, unloadBlocked } = queueWriteSetup(html, job, fetchFixture(request), {
    _currentDetailCandidateId: tag.concepts[0].candidate_id,
    _annotationDataById: { force: structuredClone(tag) },
    localStorage: { getItem: () => '' },
  });
  const run = code => vm.runInContext(code, rendered);
  run(section(html, 'function saveReviewNote(', 'async function submitFeedback(')
    + section(html, 'function renderDetailNotes(', 'function saveDetailNote('));
  const notes = rendered.document.getElementById('detailNotes');
  notes.querySelectorAll = () => notes.innerHTML.includes('data-feedback-rating') ? [button] : [];
  const getNode = rendered.document.getElementById;
  rendered.document.getElementById = id => id === 'detailFeedbackNote' ? note : getNode(id);
  const render = () => run('renderDetailNotes(_annotationDataById.force.concepts[0].folio_iri, "force")');

  run('renderDetailNotes(_annotationDataById.force.concepts[2].folio_iri, "force")');
  assert.doesNotMatch(notes.innerHTML, /data-feedback-rating|detailFeedbackNote/);
  render();
  assert.match(notes.innerHTML, /data-feedback-rating="up"/);
  if (scenario === 'sameCandidateIdentity') {
    assert.match(notes.innerHTML, /data-feedback-rating="up" aria-pressed="true"/);
    const original = structuredClone(expectation(tag));
    await run(`
      const tag = accumulatedAnnotations.find(tag => tag.id === 'force');
      const swapping = saveTagReview(tag, "promote", tag.concepts[1].candidate_id);
      saveTagReview(tag, "reject");
      swapping;
    `);
    assert.equal(nodes.get('reviewQueueNotice').hidden, true);
    assert.deepEqual(writes, [['force', 'swap']]);
    assert.equal(tag.concepts[0].reason, 'Different evidence, same class');
    assert.equal(tag.concepts[0].folio_iri, original.expected_primary.folio_iri);
    assert.notEqual(tag.concepts[0].candidate_id, original.expected_primary.candidate_id);
    rendered._annotationDataById.force = structuredClone(tag);
    render();
    assert.doesNotMatch(notes.innerHTML, /data-feedback-rating|detailFeedbackNote/);
    rendered._currentDetailCandidateId = tag.concepts[0].candidate_id;
    render();
    assert.match(notes.innerHTML, /data-feedback-rating="up" aria-pressed="false"/);
    return;
  }
  const draft = 'Explicit note';
  assert.equal(unloadBlocked(), false);
  if (scenario === 'feedbackSnapshots') {
    await button.click();
    assert.match(nodes.get('reviewQueueMessage').textContent, /This tag changed.*force.*Review it again/);
    assert.deepEqual(writes, []);
    rendered._annotationDataById.force = structuredClone(tag);
    render();
    assert.match(notes.innerHTML, /Updated elsewhere<\/textarea>/);
  }
  note.value = draft;
  note.input();
  assert.equal(unloadBlocked(), true);
  assert.equal(note.blur, undefined);
  assert.equal(nodes.get('reviewUnsavedNote').hidden, false);
  assert.equal(nodes.get('reviewExportButton').getAttribute('aria-disabled'), 'false');
  await run(`saveTagReview(accumulatedAnnotations.find(tag => tag.id === 'force'), "confirm")`);
  assert.equal(nodes.get('reviewQueueProgress').textContent, '1 of 6 reviewed');
  assert.equal(nodes.get('reviewQueueNotice').hidden, true);
  assert.deepEqual(writes, [scenario === 'feedbackSnapshots' ? ['force', 'confirm', 1] : ['force', 'confirm']]);
  render();
  assert.match(notes.innerHTML, /Explicit note<\/textarea>/);
  assert.match(notes.innerHTML, /id="reviewSaveNote"[^>]*>Save note/);
  assert.match(notes.innerHTML, /id="reviewUnsavedNote"[^>]*>Unsaved note/);
  run('stepReviewQueue(1)');
  assert.equal(nodes.get('reviewNoteDialog').open, true);
  assert.match(nodes.get('reviewQueueCurrent').innerHTML, /data-review-tag="force"/);
  nodes.get('reviewNoteDialog').returnValue = 'cancel';
  nodes.get('reviewNoteDialog').close();
  await run('saveReviewNote()');
  assert.deepEqual(writes.at(-1), ['force', 'note', draft]);
  assert.equal(tag.feedback[0].comment, draft);
  assert.equal(run('reviewNoteDraft'), null);
  assert.equal(unloadBlocked(), false);
}

async function checkRapidSetup(html, job, request, writes, scenario) {
  const [layer, id, promoted] = rapidLayers[scenario] ?? ['annotations', 'force', null];
  const fetch = fetchFixture(request);
  const attempts = [];
  const action = promoted ? 'promote' : 'reject';
  const { nodes, rendered } = queueWriteSetup(html, job, (url, options) => {
    if (options.method === 'POST') attempts.push(new URL(url).pathname.slice(origin.length));
    return fetch(url, options);
  }, { layer, id, action });
  const run = code => vm.runInContext(code, rendered);
  await run(`
    const tag = currentJob.result[layer].find(tag => tag.id === id);
    selectReviewQueueTag(null, tag, layer, false);
    const pending = saveTagReview(tag, action, reviewCandidateId(tag, reviewCandidates(tag, layer)[1], 1), layer);
    stepReviewQueue(1);
    stepReviewQueue(-1);
    selectReviewQueueTag(null, accumulatedAnnotations.find(tag => tag.id === 'complaint'), "annotations", false);
    if (!isReviewTag(reviewQueueSelection, layer, tag.id)) throw new Error("Selection moved during save");
    saveTagReview(tag, "reject", undefined, layer);
    pending;
  `);
  assert.match(nodes.get('reviewQueueCurrent').innerHTML, new RegExp(promoted ?? 'Rejected'));
  assert.equal(nodes.get('reviewQueueNotice').hidden, true);
  assert.equal(nodes.get('reviewExportButton').getAttribute('aria-disabled'), 'false');
  assert.equal(rendered.currentJob.review_export_revision, 1);
  assert.deepEqual(attempts, [`/${layer}/${id}/${promoted ? 'swap' : 'reject'}`]);
  assert.deepEqual(writes, [[id, promoted ? 'swap' : 'reject']]);
}

async function checkRecoverySetup(html, job, request, scenario, { holdRequest, requests, writes }) {
  const reload = scenario === 'reloadDuringWrite';
  const { timeout, afterCommit, status, error, cancelStatus } =
    recoveryScenarios[scenario] ?? { afterCommit: reload, timeout: !reload };
  const controller = new AbortController();
  let calls = 0;
  const fetch = fetchFixture(request);
  const { nodes, rendered, unloadBlocked } = queueWriteSetup(html, job, fetch, {
    AbortSignal: { timeout(ms) {
      assert.ok(ms > 0 && ms < 30000);
      return calls++ === 0 ? controller.signal : new AbortController().signal;
    } },
  });
  const endpoint = origin + '/annotations/force/' + (reload ? 'confirm' : 'reject');
  const held = holdRequest(endpoint, { status, error, afterCommit });
  const cancel = holdRequest(cancelPath, { status: cancelStatus });
  const run = code => vm.runInContext(code, rendered);
  const saved = run(`saveTagReview(accumulatedAnnotations.find(tag => tag.id === 'force'), "${reload ? 'confirm' : 'reject'}")`);
  await held.entered;
  assert.equal(unloadBlocked(), true);
  assert.equal(nodes.get('reviewSaveDialog').open, true);
  assert.equal(nodes.get('reviewExportButton').getAttribute('aria-disabled'), 'true');
  if (reload) {
    const restarted = queueWriteSetup(html, job, fetch, {
      sessionStorage: rendered.sessionStorage,
      window: { location: rendered.location },
      ONTOLOGY_ALLOW: new Set(), isDemoMode: false,
      resetPropositionSessionState() {}, renderProgressStages() {}, renderActivityLog() {}, setStatus() {},
      setCurrentJobId(id) { restarted.rendered.currentJobId = id; },
    });
    restarted.rendered.currentJobId = null;
    restarted.rendered.currentJob = null;
    vm.runInContext(section(html, 'function tryLoadJob(', 'function hydrateFromDemo('), restarted.rendered);
    const loading = vm.runInContext('tryLoadJob()', restarted.rendered);
    await cancel.entered;
    assert.equal(restarted.nodes.get('reviewSaveDialog').open, true);
    assert.equal(restarted.nodes.get('reviewExportButton').getAttribute('aria-disabled'), 'true');
    cancel.release();
    assert.equal(await loading, true);
    assert.equal(restarted.nodes.get('reviewQueueProgress').textContent, '1 of 6 reviewed');
    assert.equal(restarted.nodes.get('reviewQueueMessage').textContent, 'Your change was saved.');
    assert.equal(vm.runInContext('pendingReviewOperation()', restarted.rendered), null);
    held.release();
    await saved;
    return;
  }
  if (timeout) controller.abort(new DOMException('Timed out', 'TimeoutError'));
  else held.release();
  await cancel.entered;
  assert.equal(nodes.get('reviewSaveDialog').open, true);
  assert.equal(nodes.get('reviewExportButton').getAttribute('aria-disabled'), 'true');
  cancel.release();
  assert.equal(await saved, !!afterCommit);
  held.release();
  assert.equal(nodes.get('reviewSaveDialog').open, !!cancelStatus);
  assert.equal(unloadBlocked(), false);
  if (cancelStatus) {
    assert.equal(nodes.get('reviewSaveStatus').textContent, 'Connection lost — Reload');
    assert.equal(nodes.get('reviewReload').hidden, false);
    assert.equal(nodes.get('reviewExportButton').getAttribute('aria-disabled'), 'true');
    assert.ok(run('pendingReviewOperation()'));
  } else {
    assert.equal(run('pendingReviewOperation()'), null);
    assert.equal(nodes.get('reviewQueueMessage').textContent, afterCommit ? 'Your change was saved.' : 'Your change was not saved.');
    assert.match(nodes.get('reviewQueueCurrent').innerHTML, afterCommit ? /Rejected/ : /Unreviewed/);
    assert.equal(nodes.get('reviewExportButton').getAttribute('aria-disabled'), 'false');
  }
  if (timeout && !afterCommit) assert.equal((await held.finished).status, 409);
  if (scenario === 'cancelWinsAcrossPages') {
    const peer = queueSetup(html, (await request(origin)).json);
    assert.match(peer.nodes.get('reviewQueueCurrent').innerHTML, /Unreviewed/);
    for (const view of [rendered, peer.rendered]) {
      const exported = await request(origin + '/review-export?revision=' + view.currentJob.review_export_revision);
      assert.equal(exported.json.tags.find(tag => tag.tag_id === 'force').reviewer_verdict, 'unreviewed');
    }
  }
  assert.deepEqual(writes, afterCommit ? [['force', 'reject']] : []);
  assert.equal(requests.filter(([method, path]) => method === 'POST' && path === endpoint).length, 1);
}

async function checkStaleExportSetup(html, job, request) {
  const tag = job.result.annotations.find(tag => tag.id === 'force');
  const vote = await request(origin + '/annotations/force/reject', 'POST', expectation(tag));
  assert.equal(vote.json.review_export_revision, 1);
  const staleJob = structuredClone(job);
  staleJob.review_export_revision = 0;
  const staleTag = staleJob.result.annotations.find(tag => tag.id === 'force');
  staleTag.state = 'confirmed';
  staleTag.reviewer_verdict = 'unreviewed';
  const attempted = [];
  const fetch = fetchFixture(request);
  const { rendered, nodes } = queueWriteSetup(html, staleJob, (url, options) => {
    attempted.push(new URL(url).pathname + new URL(url).search);
    return fetch(url, options);
  });
  vm.runInContext(section(html, 'const EXPORT_FORMATS', 'const SAMPLES')
    + section(html, 'function renderExportButtons(', '// Synthetic Document Generator'), rendered);
  await vm.runInContext('exportFormat("json", ".json")', rendered);
  assert.deepEqual(attempted, [origin + '/export?format=json&revision=0', origin]);
  assert.match(nodes.get('reviewQueueCurrent').innerHTML, /Rejected/);
  assert.match(nodes.get('reviewQueueMessage').textContent, /The page was refreshed/);
  assert.equal(nodes.get('reviewExportButton').getAttribute('aria-disabled'), 'false');
  assert.equal(rendered.currentJob.review_export_revision, 1);
}

async function checkVerdictDownloadSetup(html, job, request) {
  const reply = await request(origin + '/review-export?revision=0');
  assert.equal(reply.headers['Content-Disposition'], `attachment; filename="${verdictFilename}"`);
  const body = JSON.stringify(reply.json);
  const headers = { 'Content-Type': 'application/json', ...reply.headers };
  assert.equal(new Headers(headers).get('X-Review-Export-Revision'), null);
  let responseBody = body;
  let transportError;
  let attached;
  let clicked;
  let blob;
  let revoke;
  const objectUrl = 'blob:fixture';
  const { rendered, nodes, clickUnblocked } = queueWriteSetup(html, job, async (url, options) => {
    assert.equal(url, base + origin + '/review-export?revision=0');
    assert.equal(options.cache, 'no-store');
    if (transportError) throw transportError;
    return new Response(responseBody, { status: reply.status ?? 200, headers });
  }, {
    setTimeout(callback, ms) {
      if (ms === 0) revoke = callback;
      else assert.equal(ms, 30000);
      return ms;
    },
    clearTimeout(ms) { assert.equal(ms, 30000); },
    URL: class extends URL {
      static createObjectURL(value) { blob = value; return objectUrl; }
      static revokeObjectURL(url) {
        assert.equal(url, objectUrl);
        assert.equal(attached, undefined);
        blob = undefined;
      }
    },
    alert(message) { assert.fail(message); },
  });
  rendered.document.body.appendChild = anchor => { attached = anchor; };
  rendered.document.createElement = name => {
    assert.equal(name, 'a');
    return {
      click() {
        assert.equal(attached, this);
        assert.equal(this.href, objectUrl);
        if (clickUnblocked(this)) clicked = this.download;
      },
      remove() { attached = undefined; },
    };
  };
  const run = code => vm.runInContext(code, rendered);
  run(section(html, 'function renderExportButtons(', '// Synthetic Document Generator'));
  const button = nodes.get('reviewExportButton');
  assert.equal(clickUnblocked(button), true);
  await button.click();
  assert.equal(clicked, verdictFilename, 'the capture listener must allow the verified anchor click');
  assert.equal(attached, undefined);
  assert.equal(await blob.text(), body);
  assert.equal(run('reviewBusy()'), false);
  revoke();
  assert.equal(blob, undefined);

  for (const [unverified, message] of [
    ['{malformed', 'Export discarded. The response could not be verified.'],
    [JSON.stringify({ ...reply.json, job_id: 'different-job' }), 'Export discarded. The response could not be verified.'],
    [JSON.stringify({ ...reply.json, exported_revision: 1 }), discardedExportNotice],
  ]) {
    clicked = undefined;
    responseBody = unverified;
    await button.click();
    assert.equal(clicked, undefined);
    assert.equal(blob, undefined);
    assert.equal(nodes.get('reviewQueueNotice').hidden, false);
    assert.equal(nodes.get('reviewQueueMessage').textContent, message);
  }
  transportError = new TypeError('Failed to fetch');
  await button.click();
  assert.equal(nodes.get('reviewQueueMessage').textContent, 'Export failed: Failed to fetch');
  assert.equal(blob, undefined);
  assert.equal(run('reviewBusy()'), false);
}

async function checkHeldExportSetup(html, job, request, scenario, { holdRequest, requests }) {
  const verdict = heldExportScenarios[scenario];
  const path = origin + (verdict ? '/review-export' : '/export');
  const savedFiles = [];
  const alerts = [];
  const fetch = fetchFixture(request);
  let holdBody;
  const { rendered, nodes } = queueWriteSetup(html, job, async (url, options) => {
    const response = await fetch(url, options);
    if (holdBody && new URL(url).pathname === path) response.blob = holdBody;
    return response;
  }, {
    URL: class extends URL {
      static createObjectURL(blob) { savedFiles.push(blob); return 'blob:fixture'; }
      static revokeObjectURL() {}
    },
    alert(message) { alerts.push(message); },
  });
  rendered.document.createElement = () => ({ click() {}, remove() {} });
  rendered.document.body.appendChild = () => {};
  vm.runInContext(section(html, 'const EXPORT_FORMATS', 'const SAMPLES')
    + section(html, 'function renderExportButtons(', '// Synthetic Document Generator'), rendered);
  const run = code => vm.runInContext(code, rendered);
  const download = () => run(verdict
    ? 'document.getElementById("reviewExportButton").click()'
    : 'exportFormat("json", ".json")');
  const held = holdRequest(path, { method: 'GET', afterCommit: true });
  const staleExport = download();
  await held.entered;
  const signal = run('reviewExports.signal');
  assert.equal(nodes.get('reviewExportButton').getAttribute('aria-disabled'), 'true');
  assert.equal(await run('saveTagReview(accumulatedAnnotations.find(tag => tag.id === "force"), "reject")'), undefined);
  assert.equal(await download(), undefined);
  assert.equal(requests.filter(([, url]) => url === path).length, 1);
  const rejected = await request(origin + '/annotations/force/reject', 'POST',
    expectation(job.result.annotations.find(tag => tag.id === 'force')));
  assert.equal(rejected.json.review_export_revision, 1);
  await run('fetchReviewSnapshot(currentJobId).then(snapshot => applyReviewSnapshot(currentJob, snapshot))');
  assert.equal(signal.aborted, true);
  held.release();
  await staleExport;
  const old = await held.finished;
  assert.equal(verdict ? old.json.exported_revision : old.headers['X-Review-Export-Revision'], verdict ? 0 : '0');
  assert.equal(nodes.get('reviewQueueMessage').textContent, discardedExportNotice);
  assert.equal(savedFiles.length, 0);
  assert.equal(nodes.get('reviewExportButton').getAttribute('aria-disabled'), 'false');
  assert.equal(rendered.currentJob.review_export_revision, 1);

  // Resolve the headers at the current revision, then delay the body while the
  // displayed revision advances. This exercises the last check even without an abort.
  let bodyStarted, finishBody;
  const bodyEntered = new Promise(resolve => { bodyStarted = resolve; });
  holdBody = () => new Promise(resolve => { finishBody = resolve; bodyStarted(); });
  const lateBody = download();
  await bodyEntered;
  run('currentJob.review_export_revision = 2');
  finishBody(new Blob([JSON.stringify({ job_id: job.id, exported_revision: 1 })]));
  await lateBody;
  assert.equal(savedFiles.length, 0);
  assert.equal(nodes.get('reviewQueueMessage').textContent, discardedExportNotice);
  assert.deepEqual(alerts, []);

  holdBody = null;
  run('currentJob.review_export_revision = 1; renderReviewExportControls()');
  await download();
  assert.equal(savedFiles.length, 1);
  const payload = JSON.parse(await savedFiles[0].text());
  if (verdict) {
    assert.equal(payload.exported_revision, 1);
    assert.equal(payload.tags.find(tag => tag.tag_id === 'force').reviewer_verdict, 'rejected');
  } else {
    assert.equal(payload.annotations.some(tag => tag.id === 'force'), false);
  }
}

async function checkStoppedExportSetup(html, job, request, scenario) {
  const timedOut = scenario === 'timedOutRegularExport';
  const path = origin + (timedOut ? '/export?format=json&revision=0' : '/review-export?revision=0');
  const fetch = fetchFixture(request);
  let bodyStarted, finishBody, deadline, exportSignal;
  const bodyEntered = new Promise(resolve => { bodyStarted = resolve; });
  const savedFiles = [];
  const { rendered, nodes, clickUnblocked } = queueWriteSetup(html, job, async (url, options) => {
    const response = await fetch(url, options);
    if (new URL(url).pathname + new URL(url).search === path) {
      exportSignal = options.signal;
      response.blob = () => new Promise(resolve => { finishBody = resolve; bodyStarted(); });
    }
    return response;
  }, {
    setTimeout(callback, ms) {
      assert.equal(ms, 30000);
      deadline = callback;
      return 1;
    },
    clearTimeout(id) {
      assert.equal(id, 1);
      deadline = null;
    },
    URL: class extends URL {
      static createObjectURL(blob) { savedFiles.push(blob); return 'blob:fixture'; }
      static revokeObjectURL() {}
    },
    alert(message) { assert.fail(message); },
  });
  rendered.document.createElement = () => ({ click() {}, remove() {} });
  rendered.document.body.appendChild = () => {};
  const run = code => vm.runInContext(code, rendered);
  run(section(html, 'const EXPORT_FORMATS', 'const SAMPLES')
    + section(html, 'function renderExportButtons(', '// Synthetic Document Generator'));
  const cancel = nodes.get('reviewExportCancel');
  assert.equal(cancel.hidden, true);
  const pending = timedOut ? run('exportFormat("json", ".json")') : nodes.get('reviewExportButton').click();
  await bodyEntered;
  assert.equal(cancel.hidden, false);
  assert.equal(run('reviewBusy()'), true);
  assert.equal(typeof deadline, 'function');
  if (timedOut) deadline();
  else {
    assert.equal(clickUnblocked(nodes.get('reviewExportButton')), false);
    assert.equal(clickUnblocked(cancel), true);
    cancel.click();
  }
  assert.equal(exportSignal.aborted, true);
  assert.equal(run('reviewBusy()'), false);
  assert.equal(cancel.hidden, true);
  assert.equal(deadline, null);
  assert.equal(nodes.get('reviewQueueMessage').textContent, stoppedExportScenarios[scenario]);
  assert.equal(nodes.get('reviewQueueNotice').hidden, false);
  assert.equal(savedFiles.length, 0);

  // A late body at the same revision still cannot become a download.
  finishBody(new Blob(['{"exported_revision":0}']));
  await pending;
  assert.equal(savedFiles.length, 0);
  await run('saveTagReview(accumulatedAnnotations.find(tag => tag.id === "force"), "reject")');
  assert.match(nodes.get('reviewQueueCurrent').innerHTML, /Rejected/);
}

async function checkSettlementRefreshRetrySetup(html, job, request, scenario, { holdRequest, requests, writes }) {
  const reload = scenario === 'reloadSettlementRefreshRetry';
  const write = holdRequest(origin + '/annotations/force/reject', { afterCommit: true });
  const first = holdRequest(origin, { method: 'GET' });
  const retry = holdRequest(origin, { method: 'GET', afterCommit: true });
  const fetch = fetchFixture(request);
  const pendingRequests = [];
  const timeout = { timeout(ms) {
    assert.ok(ms > 0 && ms < 30000);
    const controller = new AbortController();
    pendingRequests.push(controller);
    return controller.signal;
  } };
  const old = queueWriteSetup(html, job, fetch, { AbortSignal: timeout });
  const saving = vm.runInContext('saveTagReview(accumulatedAnnotations.find(tag => tag.id === "force"), "reject")', old.rendered);
  await write.entered;
  let view = old, settling = saving;
  if (reload) {
    view = queueWriteSetup(html, job, fetch, {
      AbortSignal: timeout, sessionStorage: old.rendered.sessionStorage, window: { location: old.rendered.location },
      ONTOLOGY_ALLOW: new Set(), isDemoMode: false,
      resetPropositionSessionState() {}, renderProgressStages() {}, renderActivityLog() {}, setStatus() {},
      setCurrentJobId(id) { view.rendered.currentJobId = id; },
    });
    view.rendered.currentJobId = null;
    view.rendered.currentJob = null;
    vm.runInContext(section(html, 'function tryLoadJob(', 'function hydrateFromDemo('), view.rendered);
    settling = vm.runInContext('tryLoadJob()', view.rendered);
  } else {
    pendingRequests[0].abort(new DOMException('Write timed out', 'TimeoutError'));
  }
  const { rendered, nodes } = view;
  const run = code => vm.runInContext(code, rendered);
  await first.entered;
  assert.equal(run('pendingReviewOperation()'), null);
  assert.equal(run('reviewBusy()'), true);
  assert.equal(nodes.get('reviewSaveDialog').open, false);
  assert.equal(nodes.get('reviewQueueMessage').textContent, 'Your change was saved.');
  pendingRequests.at(-1).abort(new DOMException('Snapshot timed out', 'TimeoutError'));
  assert.equal(await settling, true);
  first.release();
  const refresh = nodes.get('reviewRefresh');
  assert.equal(refresh.hidden, false);
  assert.equal(rendered.document.activeElement, refresh);
  assert.equal(nodes.get('reviewQueueMessage').textContent, 'Your change was saved. Review could not be refreshed.');
  assert.equal(nodes.get('reviewExportButton').getAttribute('aria-disabled'), 'true');
  assert.equal(run('reviewBusy()'), true);
  const refreshing = refresh.click();
  await retry.entered;
  assert.equal(refresh.hidden, true);
  assert.equal(await refresh.click(), undefined);
  retry.release();
  await refreshing;
  assert.equal(run('reviewBusy()'), false);
  if (reload) run('selectReviewQueueTag(null, accumulatedAnnotations.find(tag => tag.id === "force"), "annotations", false)');
  assert.match(nodes.get('reviewQueueCurrent').innerHTML, /Rejected/);
  assert.equal(nodes.get('reviewExportButton').getAttribute('aria-disabled'), 'false');
  assert.equal(rendered.currentJob.review_export_revision, 1);
  assert.equal(nodes.get('reviewQueueMessage').textContent, 'Your change was saved.');
  assert.equal(requests.filter(([, url]) => cancelPath.test(url)).length, 1);
  write.release();
  await saving;
  assert.deepEqual(writes, [['force', 'reject']]);
}

async function checkTransitionSetup(html, job, request, { holdRequest, writes }) {
  const fetch = fetchFixture(request);
  const { rendered, nodes, unloadBlocked } = queueWriteSetup(html, job, fetch, {
    activeOntology: 'folio', OVERLAP_EXEMPLAR_DEMO_SLUGS: new Set(),
    demoUrl: slug => base + '/static/demos/' + slug + '.json',
    hydrateFromDemo() { rendered.currentJobId = 'demo'; },
    renderPostJob() {}, postJobMode: () => 'job',
    applyPostJobPayload() {}, clearWorkspace() { rendered.currentJobId = null; },
  });
  rendered.document.querySelector = () => null;
  vm.runInContext(section(html, 'async function postJobRequest(', 'function renderPropositionsTab(')
    + section(html, 'function loadDemoExemplar(', 'async function tryLoadDemo(')
    + section(html, 'function clearAll(', 'function clearWorkspace(')
    + '\nlet postJobError, postJobSeq = 0, postJobPollCount = 0;', rendered);
  const run = code => vm.runInContext(code, rendered);
  const patch = holdRequest(origin + '/post-job', { method: 'PATCH' });
  const patched = run('postJobRequest("/post-job", { method: "PATCH", body: JSON.stringify({ review_before_continuing: true }) })');
  await patch.entered;
  assert.equal(nodes.get('reviewSaveDialog').open, true);
  run(`setReviewQueueTag("annotations", "complaint"); clearAll(); loadDemoExemplar("rich_motion");
    saveTagReview(accumulatedAnnotations[0], "reject");`);
  assert.equal(run('reviewQueueSelection.id'), 'force');
  assert.equal(run('currentJobId'), job.id);
  assert.deepEqual(writes, []);
  patch.release();
  assert.equal(await patched, true);

  rendered.renderDetailNotes = () => {};
  run('reviewNoteDraft = { id: "force" }; clearAll()');
  assert.equal(nodes.get('reviewNoteDialog').open, true);
  assert.equal(unloadBlocked(), true);
  nodes.get('reviewNoteDialog').returnValue = 'discard';
  await nodes.get('reviewNoteDialog').close();
  await Promise.resolve();
  assert.equal(run('currentJobId'), null);
  assert.equal(unloadBlocked(), false);

  rendered.currentJobId = job.id;
  const demo = holdRequest('/static/demos/rich_motion.json', { method: 'GET' });
  const loaded = run('loadDemoExemplar("rich_motion", { pushUrl: false })');
  await demo.entered;
  run('saveTagReview(accumulatedAnnotations[0], "reject")');
  assert.deepEqual(writes, []);
  demo.release();
  await loaded;
  assert.equal(run('currentJobId'), 'demo');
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
, rendered);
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
    isReviewSet: () => true, reviewBusy: () => false, escapeAttr: String, escapeHtml: String, httpUrl: value => value,
    _propertyDataById: propertyTags, _individualDataById: individualTags,
    selectReviewQueueTag: () => true, canSelectReviewTag: () => true, _positionTooltip: () => {}, _loadIndividualClassDetail: () => {},
    getBranchColor: () => '#ff0000', document: { getElementById: () => tooltip },
  });
  const section = (start, end) => html.slice(html.indexOf(start), html.indexOf(end, html.indexOf(start)));
  vm.runInContext([
    section('function overlapSpanState(', 'function showIndividualTooltip('),
    section('function showPropertyTooltip(', 'function annotationSpanForId('),
    section('function primaryIndividualClass(', 'function reviewCandidates('),
    section('const reviewVerdictLabels', 'let reviewExports'),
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
    isReviewSet: () => false, reviewBusy: () => false, fullConceptIri: value => value,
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

function checkExportLocators(html, job) {
  const queueHeader = section(html, '<div class="review-queue-header">', '<div class="review-queue-nav">');
  assert.match(queueHeader, /<button id="reviewExportButton" type="button"[^>]*>Export verdicts<\/button>/);
  assert.doesNotMatch(queueHeader, /\bhref\s*=|<a\b/);
  assert.equal(html.split('id="reviewExportButton"').length - 1, 1);
  assert.match(html, /<button id="reviewExportCancel" type="button"[^>]*hidden>Cancel export<\/button>/);
  assert.equal(html.split('id="reviewExportCancel"').length - 1, 1);

  const isReviewSet = () => job.review_capability?.is_review_set === true;
  const { nodes, rendered } = queueSetup(html, job, { isReviewSet });
  const exportButtons = vm.runInContext(section(html, 'const EXPORT_FORMATS', 'const SAMPLES')
    + section(html, 'function renderExportButtons(', '// Synthetic Document Generator')
    + '\nrenderExportButtons(); EXPORT_FORMATS;', rendered);
  const markup = nodes.get('exportButtons').innerHTML;
  assert.doesNotMatch(markup, /\bhref\s*=|<a\b/);
  if (job.reimport_required) {
    assert.doesNotMatch(markup, /<button\b/);
    return;
  }
  const buttons = markup.match(/<button\b[^>]*>/g);
  assert.equal(buttons.length, exportButtons.length);
  for (const [index, { name, ext }] of exportButtons.entries()) {
    const type = isReviewSet() ? ' type="button"' : '';
    assert.equal(buttons[index], `<button${type} class="secondary export-btn" onclick="exportFormat('${name}', '${ext}')">`);
  }
  assert.equal(exportButtons[0].name, 'json');
  assert.equal(exportButtons[0].ext, '.json');
}

function checkModalLocators(html, job) {
  const { nodes, rendered } = queueSetup(html, structuredClone(job));
  vm.runInContext(section(html, 'const EXPORT_FORMATS', 'const SAMPLES')
    + section(html, 'function renderExportButtons(', '// Synthetic Document Generator')
    + '\nrenderExportButtons();', rendered);
  const exportButtons = nodes.get('exportButtons').innerHTML;
  const card = nodes.get('reviewQueueCurrent').innerHTML;
  const generated = {
    '#reviewQueueCurrent button[data-review-action="confirm"]': [card, /<button[^>]*data-review-action="confirm"/],
    '#reviewQueueCurrent button[data-review-action="reject"]': [card, /<button[^>]*data-review-action="reject"/],
    '#reviewQueueCurrent button[data-review-action="promote"]': [card, /<button[^>]*data-review-action="promote"/],
    '#reviewQueueCurrent summary': [card, /<summary>Alternatives/],
    '#reviewSetLinks a': [section(html, 'async function loadReviewSets(', 'function isReviewSet('), /createElement\('a'\)[\s\S]*links.append\(link\)/],
    '#exportButtons button.export-btn': [exportButtons, /<button type="button" class="secondary export-btn" onclick="exportFormat\('json', '.json'\)"/],
    '#annotatedText .annotation-span': [section(html, 'function _buildAnnotationSpan(', 'function overlapSpanState('), /<span class="annotation-span/],
    '#annotatedText .property-span': [section(html, 'function _buildPropertySpan(', 'function _buildIndividualSpan('), /<span class="property-span/],
    '#annotatedText .individual-span': [section(html, 'function _buildIndividualSpan(', 'function showIndividualTooltip('), /<span class="individual-span/],
  };
  for (const selector of modalControls) {
    if (generated[selector]) assert.match(...generated[selector], selector);
    else assert.ok(html.includes(`id="${selector.slice(1)}"`), selector);
  }
  assert.match(html, /<dialog id="reviewSaveDialog"[^>]*aria-labelledby="reviewSaveStatus"/);
  assert.match(html, /id="reviewQueueMessage" role="alert"[\s\S]*id="tab-annotated"/);
  for (const id of ['reviewQueueMessage', 'reviewExportButton', 'reviewSaveDialog', 'reviewRefresh']) {
    assert.equal(html.split(`id="${id}"`).length - 1, 1, id);
  }
  assert.match(html, /id="reviewQueueNotice"[^>]*>[\s\S]*<button id="reviewRefresh"[^>]*type="button"[^>]*hidden>Refresh<\/button>\s*<\/div>/);
  assert.equal(exportButtons.match(/<button[^>]*onclick="exportFormat\('json', '.json'\)"/g).length, 1);
  assert.match(card, /id="reviewQueueSelection"[\s\S]*<span class="status-chip">Unreviewed<\/span>/);
  assert.match(html, /id="postJobReviewToggle" onchange="onPostJobToggle/);
  assert.match(html, /onclick="openNewEnrichment\(\)"/);
  assert.match(html, /id="tabbtn-export"[^>]*>Export<\/div>/);
  assert.match(html, /<p id="reviewSaveStatus"[^>]*>Saving…<\/p>/);
  assert.match(html, /<button id="reviewReload"[^>]*>Reload<\/button>/);
  assert.match(html, /<dialog id="reviewNoteDialog"[^>]*aria-labelledby="reviewNoteDialogHeading"/);
  assert.match(html, /<h3 id="reviewNoteDialogHeading">Unsaved note<\/h3>/);
  assert.match(html, /<form method="dialog">\s*<button[^>]*value="cancel" autofocus>Keep editing/);
  assert.match(html, /value="discard">Discard note/);
  assert.match(html, /value="save">Save note/);
  assert.match(html, /id="tabbtn-annotated"[^>]*>Annotated Text<\/div>/);
  assert.match(html, /id="tabbtn-export"[^>]*>Export<\/div>/);
  assert.match(html, /<div[^>]*id="tooltip" role="dialog"/);
  assert.match(section(html, 'function reviewTagPicker(', 'let reviewExports'), /<select aria-label=/);
  assert.match(section(html, 'function _showIndividualMultiOverlay(', 'function repositionTooltip('), /<div class="multi-pill"/);
  assert.match(section(html, 'function renderDetailNotes(', 'function saveDetailNote('), /<textarea[^>]*id="detailFeedbackNote"/);
  assert.match(section(html, 'function renderDetailNotes(', 'function saveDetailNote('), /data-feedback-rating="down"/);
  assert.match(html, /<button[^>]*id="reviewSaveNote"/);
  assert.match(html, /<p id="reviewCurrentNote">Current saved note:/);
  rendered.crypto = { getRandomValues: bytes => bytes.fill(0) };
  assert.equal(vm.runInContext('newReviewOperationId()', rendered), '00000000-0000-4000-8000-000000000000');
  assert.match(html, /<span id="reviewUnsavedNote" role="status"/);
  assert.equal(nodes.get('exportDismissedLabel').textContent, 'Include dismissed tags');
  vm.runInContext(`
    const force = accumulatedAnnotations.find(tag => tag.id === 'force');
    force.state = force.reviewer_verdict = 'rejected';
    renderReviewQueue();
  `, rendered);
  assert.match(nodes.get('reviewQueueCurrent').innerHTML, /data-review-action="restore">Restore/);
  assert.match(nodes.get('reviewQueueCurrent').innerHTML, /id="reviewQueueSelection"[\s\S]*<span class="status-chip">Rejected<\/span>/);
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
    const setup = await openFixture({ newPage: async () => page }, scenario);
    const { job, writes, releaseCatalog, holdNextWrite } = setup;
    const request = (pathname, method = 'GET', body = null) => handler({
      request: () => ({
        url: () => base + pathname,
        method: () => method,
        postData: () => body === null ? null : JSON.stringify(body),
        postDataJSON: () => body && method !== 'GET'
          ? { operation_id: randomUUID(), ...body } : body,
      }),
      fulfill: response => structuredClone(response),
      abort: error => ({ error }),
    });

    const { body: html } = await request('/');
    checkExportLocators(html, job);
    assert.match(html, /function tryLoadJob\(/);
    if (scenario === 'reviewSet') checkModalLocators(html, job);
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
    if (rapidLayers[scenario] || scenario === 'rapidDoubleClick') await checkRapidSetup(html, job, request, writes, scenario);
    if (recoveryScenarios[scenario] || ['reloadDuringWrite', 'cancelWinsAcrossPages'].includes(scenario)) await checkRecoverySetup(html, job, request, scenario, setup);
    if (scenario === 'staleExportAcrossPages') await checkStaleExportSetup(html, job, request);
    if (scenario === 'verdictDownloadCleanup') await checkVerdictDownloadSetup(html, job, request);
    if (scenario in heldExportScenarios) await checkHeldExportSetup(html, job, request, scenario, setup);
    if (scenario in stoppedExportScenarios) await checkStoppedExportSetup(html, job, request, scenario);
    if (['settlementRefreshRetry', 'reloadSettlementRefreshRetry'].includes(scenario)) {
      await checkSettlementRefreshRetrySetup(html, job, request, scenario, setup);
    }
    if (scenario === 'transitionAndToggleGate') await checkTransitionSetup(html, job, request, setup);
    if (scenario === 'detailNavigation') await checkDetailNavigationSetup(html, job, request, writes);
    if (scenario === 'popoverConflict') checkClassPickerSetup(html, job, writes);
    if (scenario === 'propertyCardPicker') checkPropertyCardPickerSetup(html, job);
    if (scenario === 'reviewReimport') {
      const { nodes, rendered } = queueSetup(html, job);
      assert.equal(nodes.get('reviewReimportNotice').hidden, false);
      assert.match(html, /id="reviewReimportNotice"[^>]*>Re-import this review set/);
      assert.equal(nodes.get('reviewExportButton').hidden, true);
      assert.doesNotMatch(nodes.get('reviewQueueCurrent').innerHTML, /data-review-action/);
      const exportCode = section(html, 'const EXPORT_FORMATS', 'const SAMPLES')
        + section(html, 'function renderExportButtons(', '// Synthetic Document Generator') + '\nrenderExportButtons();';
      vm.runInContext(exportCode, rendered);
      const eligible = queueSetup(html, { ...job, reimport_required: false });
      vm.runInContext(exportCode, eligible.rendered);
      assert.match(eligible.nodes.get('exportButtons').innerHTML, /exportFormat\('json', '.json'\)/);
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
      await checkFeedbackSetup(html, job, request, writes, scenario);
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
        if (scenario === 'popoverConflict') {
          const retry = await request(route + 'swap', 'POST', { ...expectation(tag), candidate_id: targetId(tag, 'annotations') });
          assert.equal(retry.status, 200);
          assert.equal(retry.json.annotation.concepts[0].folio_label, 'Civil Rights Claim');
          const { nodes, rendered } = queueSetup(html, job);
          vm.runInContext('selectReviewQueueTag(null, accumulatedAnnotations.find(tag => tag.id === "overlap"), "annotations", false)', rendered);
          assert.match(nodes.get('reviewQueueCurrent').innerHTML,
            /id="reviewQueueSelection"[\s\S]*<strong class="chip-label">Civil Rights Claim<\/strong>/);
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
        const { status, json } = await request(new URL(href).pathname + new URL(href).search);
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
    const deadline = setTimeout(() => {
      console.error('Browser fixture setup timed out');
      process.exitCode = 1;
    }, 10000);
    try {
      await checkSetups();
    } finally {
      clearTimeout(deadline);
    }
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
    const setup = await openFixture(browser, selectedScenario);
    const { page, errors, writes, releaseCatalog, holdNextWrite } = setup;
    await scenarios[selectedScenario](page, writes, selectedScenario, releaseCatalog, holdNextWrite, setup);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
