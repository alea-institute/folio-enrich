// Two tabs open on one job keep each other's work. Driven by backend/tests/test_two_tabs_browser.py.
const assert = require('node:assert/strict');
const { ORIGIN, openApp, makeJob, makeTag, run } = require('./page_harness.cjs');

const TEXT = 'Tenant pays rent.';
const JOB_ID = '11111111-1111-4111-8111-111111111111';

// The server follows the API: a rating sent without a comment keeps the saved note.
async function openTwo(browser) {
  const job = makeJob(JOB_ID, TEXT, { annotations: [makeTag(TEXT, 'Tenant', 'party', ['Lessee']), makeTag(TEXT, 'rent', 'rent', ['Rent'])] });
  const tag = id => job.result.annotations.find(item => item.id === id);
  const state = { job, tag, loads: 0 };
  const app = await openApp(browser, ({ path, method, body }) => {
    if (path === `/enrich/${JOB_ID}`) { state.loads += 1; if (state.down) return 'abort'; return { json: structuredClone(job) }; }
    if (path === '/feedback' && method === 'POST') {
      const saved = tag(body.annotation_id).feedback[0];
      tag(body.annotation_id).feedback = [{ rating: body.rating, comment: body.comment ?? saved?.comment ?? '' }];
      return { status: 201, json: {} };
    }
    const edit = path.match(/annotations\/(\w+)\/(reject|restore)$/);
    if (edit) { tag(edit[1]).state = edit[2] === 'reject' ? 'rejected' : 'confirmed'; return { json: { same_concept_count: 0 } }; }
    return undefined;
  }, { query: `?job=${JOB_ID}` });
  const second = await app.page.context().newPage();
  await second.goto(`${ORIGIN}/?job=${JOB_ID}`);
  for (const page of [app.page, second]) {
    await page.locator('.annotation-span').first().waitFor();
    await page.waitForFunction(() => !location.search.includes('job='));
  }
  await app.settled();
  return { ...app, first: app.page, second, state };
}

const openTag = (page, id) => page.locator(`.annotation-span[data-ann-id="${id}"]`).click();
const rate = (page, rating) => page.locator(`#tooltip [data-rating="${rating}"]`).click();

async function rateWithNote(page, id, rating, note) {
  await openTag(page, id);
  await rate(page, rating);
  await page.locator('#tooltipNoteInput').fill(note);
  await page.keyboard.press('Escape');
}

async function ratingKeepsANoteThisTabNeverSaw(browser) {
  const { second, state, errors } = await openTwo(browser);
  // A colleague's browser wrote this, so no tab here heard about it.
  state.tag('party').feedback = [{ rating: 'up', comment: 'Landlord, not tenant' }];
  await openTag(second, 'party');
  await rate(second, 'down');
  await second.waitForTimeout(400);
  assert.deepEqual(state.tag('party').feedback, [{ rating: 'down', comment: 'Landlord, not tenant' }]);
  assert.deepEqual(errors, []);
}

async function otherTabShowsTheEdit(browser) {
  const { first, second, state, errors } = await openTwo(browser);
  await rateWithNote(first, 'party', 'down', 'Wrong party');
  await openTag(first, 'rent');
  await first.locator('#tooltip [data-remove-tag]').click();
  await first.locator('#tooltip').getByRole('button', { name: 'Remove', exact: true }).click();
  await second.waitForFunction(() => _noteCache.party === 'Wrong party' && _dismissedCache.rent, null, { timeout: 4000 });
  await openTag(second, 'party');
  assert.equal(await second.locator('#tooltipNoteInput').inputValue(), 'Wrong party');
  assert.equal(await second.locator('#tooltip [data-rating="down"]').getAttribute('aria-pressed'), 'true');
  // The tabs stop talking once they agree.
  const loads = state.loads;
  await second.waitForTimeout(800);
  assert.equal(state.loads, loads);
  assert.deepEqual(errors, []);
}

async function openNoteOutlastsTheOtherTab(browser) {
  const { first, second, state, errors } = await openTwo(browser);
  await openTag(second, 'party');
  await rate(second, 'up');
  await second.locator('#tooltipNoteInput').fill('Half-written');
  await rateWithNote(first, 'rent', 'down', 'Not rent');
  await second.waitForTimeout(700);
  assert.equal(await second.locator('#tooltipNoteInput').inputValue(), 'Half-written');
  await second.keyboard.press('Escape');
  await second.waitForFunction(() => _noteCache.rent === 'Not rent', null, { timeout: 4000 });
  assert.equal(state.tag('party').feedback[0].comment, 'Half-written');
  assert.equal(state.tag('rent').feedback[0].comment, 'Not rent');
  assert.deepEqual(errors, []);
}

async function clearedNoteIsStillDeleted(browser) {
  const { first, state } = await openTwo(browser);
  await rateWithNote(first, 'party', 'down', 'Wrong party');
  await first.waitForTimeout(300);
  await rateWithNote(first, 'party', 'down', '');
  await first.waitForTimeout(400);
  assert.equal(state.tag('party').feedback[0].comment, '');
}

async function openPopoverOutlastsTheOtherTab(browser) {
  const { first, second } = await openTwo(browser);
  await openTag(second, 'party');
  await rateWithNote(first, 'rent', 'down', 'Not rent');
  await second.waitForTimeout(700);
  assert.ok(await second.locator('#tooltip.visible').count(), 'the other tab closed the popover');
  await second.keyboard.press('Escape');
  await second.waitForFunction(() => _noteCache.rent === 'Not rent', null, { timeout: 4000 });
}

// A long document's job is many megabytes, so a tab that has to wait must not keep asking.
async function waitingTabDoesNotKeepAsking(browser) {
  const { first, second, state } = await openTwo(browser);
  await openTag(second, 'party');
  await rate(second, 'up');
  await second.keyboard.press('Escape');
  await second.locator('#detailNotes textarea').first().focus();
  await first.waitForFunction(() => _feedbackCache.party === 'up', null, { timeout: 4000 });
  const loads = state.loads;
  await rateWithNote(first, 'rent', 'down', 'Not rent');
  await second.waitForTimeout(3000);
  assert.equal(state.loads, loads, 'the tab asked for the job while its reader was in a note');
  await second.evaluate(() => document.activeElement.blur());
  await second.waitForFunction(() => _noteCache.rent === 'Not rent', null, { timeout: 4000 });
  assert.equal(state.loads, loads + 1);
}

async function silentServerIsAskedLessOften(browser) {
  const { first, second, state } = await openTwo(browser);
  await openTag(first, 'rent');
  state.down = true;
  const loads = state.loads;
  await rate(first, 'down');
  await second.waitForTimeout(6000);
  assert.ok(state.loads - loads <= 4, `asked ${state.loads - loads} times`);
  state.down = false;
  await second.waitForFunction(() => _feedbackCache.rent === 'down', null, { timeout: 8000 });
}

run({ waitingTabDoesNotKeepAsking, silentServerIsAskedLessOften, ratingKeepsANoteThisTabNeverSaw, otherTabShowsTheEdit, openNoteOutlastsTheOtherTab, openPopoverOutlastsTheOtherTab, clearedNoteIsStillDeleted });
