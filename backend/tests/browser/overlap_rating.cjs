// Driven by backend/tests/test_overlap_rating_browser.py.
const assert = require('node:assert/strict');
const { openApp, makeJob, makeTag, run } = require('./page_harness.cjs');

const TEXT = 'The class action complaint was filed.';
const JOB = '11111111-1111-4111-8111-111111111111';

async function openOverlap(browser, { fail = false } = {}) {
  const job = makeJob(JOB, TEXT, { annotations: [
    makeTag(TEXT, 'class action complaint', 'outer', ['Complaint']),
    makeTag(TEXT, 'class action complaint', 'inner', ['Class']),
  ] });
  const saved = [];
  const app = await openApp(browser, ({ method, path, body }) => {
    if (method === 'GET' && path === `/enrich/${JOB}`) return { json: job };
    if (path !== '/feedback') return undefined;
    if (fail) return { status: 500, json: {} };
    saved.push([body.annotation_id, body.rating]);
    // The server puts each rating on the job, so the next read returns it.
    job.result.annotations.find(tag => tag.id === body.annotation_id).feedback = [{ rating: body.rating, comment: body.comment }];
    return { status: 201, json: { id: 'fb' } };
  }, { query: `?job=${JOB}` });
  const { page } = app;
  await page.locator('.annotation-span.multi-branch').click();
  const pill = label => page.locator('#tooltip .multi-pill').filter({ has: page.getByText(label, { exact: true }) });
  await pill('Class').waitFor();
  return { ...app, saved, pill };
}

async function eachTagKeepsItsOwnRating(browser) {
  const { page, errors, settled, saved, pill } = await openOverlap(browser);
  await pill('Class').locator('[data-rating="down"]').click();
  await pill('Complaint').locator('[data-rating="up"]').click();
  await settled();
  assert.deepEqual(errors, []);
  assert.deepEqual(saved, [['inner', 'down'], ['outer', 'up']]);
  assert.equal(await pill('Class').locator('.active-down').count(), 1);
  assert.equal(await pill('Complaint').locator('.active-up').count(), 1);
  assert.equal(await page.locator('#tooltip .active-up, #tooltip .active-down').count(), 2);

  // Both ratings are still there after the popover closes and the page reloads.
  await page.reload();
  await page.locator('.annotation-span.multi-branch').click();
  await pill('Class').locator('.active-down').waitFor();
  await pill('Complaint').locator('.active-up').waitFor();
}

async function refusedRatingSaysSo(browser) {
  const { page, errors, pill } = await openOverlap(browser, { fail: true });
  await pill('Class').locator('[data-rating="up"]').click();
  await page.getByRole('alert').filter({ hasText: 'Your rating was not saved. Try again.' }).waitFor();
  assert.equal(await pill('Class').locator('.active-up').count(), 0);
  assert.deepEqual(errors, []);
}

run({ eachTagKeepsItsOwnRating, refusedRatingSaysSo });
