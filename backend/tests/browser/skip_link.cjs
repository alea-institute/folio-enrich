// A keyboard reader jumps past the controls to the first tag. Driven by backend/tests/test_skip_link_browser.py.
const assert = require('node:assert/strict');
const { openApp, makeJob, makeTag, run } = require('./page_harness.cjs');

const TEXT = 'Tenant pays rent to the Landlord.';
const JOB = '11111111-1111-4111-8111-111111111111';

async function openJob(browser, options, annotations = [makeTag(TEXT, 'rent', 'rent', ['Rent']), makeTag(TEXT, 'Landlord', 'landlord', ['Landlord'])]) {
  const app = await openApp(browser, ({ path }) => (path === `/enrich/${JOB}` ? { json: makeJob(JOB, TEXT, { annotations }) } : undefined),
    { query: `?job=${JOB}`, ...options });
  await app.page.waitForFunction(() => document.getElementById('annotatedText').textContent.includes('Tenant'));
  await app.settled();
  return app;
}
const focused = page => page.evaluate(() => document.activeElement.dataset.annId || document.activeElement.id);

async function reachesFirstTag(browser, options) {
  const { page, errors } = await openJob(browser, options);
  const link = page.locator('#skipLink');
  assert.ok((await link.boundingBox()).width <= 1, 'the link shows before it has focus');
  await page.keyboard.press('Tab');
  assert.equal(await focused(page), 'skipLink');
  const box = await link.boundingBox();
  assert.ok(box.width > 80 && box.height >= 24 && box.x >= 0 && box.x + box.width <= page.viewportSize().width, JSON.stringify(box));
  assert.equal(await page.evaluate(() => {
    const { left, top, width, height } = document.getElementById('skipLink').getBoundingClientRect();
    return document.elementFromPoint(left + width / 2, top + height / 2).id;
  }), 'skipLink', 'something covers the link');
  await page.keyboard.press('Enter');
  assert.equal(await focused(page), 'rent');
  await page.locator('#annotatedText .annotation-span:focus').waitFor();
  assert.equal(new URL(page.url()).hash, '');
  await page.keyboard.press('Enter');
  await page.locator('#tooltip [data-remove-tag]').waitFor();
  assert.deepEqual(errors, []);
}

const reachesFirstTagOnAPhone = browser => reachesFirstTag(browser, { viewport: { width: 390, height: 844 } });

async function leavesAnotherTab(browser) {
  const { page } = await openJob(browser);
  await page.locator('#tabbtn-metadata').click();
  await page.locator('#skipLink').focus();
  await page.keyboard.press('Enter');
  assert.equal(await focused(page), 'rent');
  assert.equal(await page.locator('#tabbtn-annotated').getAttribute('aria-selected'), 'true');
}

async function absentWithoutTags(browser) {
  const { page } = await openJob(browser, {}, []);
  assert.equal(await page.locator('#skipLink').isVisible(), false);
  await page.keyboard.press('Tab');
  assert.notEqual(await focused(page), 'skipLink');
}

async function goesWithTheDocument(browser) {
  const { page } = await openJob(browser);
  await page.getByRole('button', { name: 'Clear', exact: true }).click();
  await page.waitForFunction(() => document.getElementById('skipLink').hidden);
}

run({ reachesFirstTag, reachesFirstTagOnAPhone, leavesAnotherTab, absentWithoutTags, goesWithTheDocument });
