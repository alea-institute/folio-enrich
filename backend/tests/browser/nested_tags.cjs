// Words that carry a concept, an individual, and a property let the reader reach each one.
// Driven by backend/tests/test_nested_tags_browser.py.
const assert = require('node:assert/strict');
const { openApp, makeJob, makeTag, run } = require('./page_harness.cjs');

const TEXT = 'The premises are in Missouri and Landlord shall repair the roof.';
const at = words => ({ start: TEXT.indexOf(words), end: TEXT.indexOf(words) + words.length, text: words });

async function open(browser, options) {
  const job = makeJob('00000000-0000-4000-8000-000000000001', TEXT, { annotations: [makeTag(TEXT, 'Missouri', 'c1', ['Missouri']), makeTag(TEXT, 'Landlord', 'c2', ['Landlord']), makeTag(TEXT, 'repair', 'c3', ['Repair'])] });
  job.result.individuals = [{ id: 'i1', name: 'State of Missouri', mention_text: 'Missouri', individual_type: 'named_entity', confidence: 0.9, span: at('Missouri'), class_links: [] }];
  job.result.properties = [{ id: 'p1', property_text: 'repair', folio_label: 'repairs', confidence: 0.8, span: at('repair') }];
  const rejected = [];
  const { page, errors } = await openApp(browser, ({ method, path }) => {
    if (path === `/enrich/${job.id}`) return { json: job };
    if (method === 'POST' && path.endsWith('/reject')) { rejected.push(path.split('/').at(-2)); return { json: { same_concept_count: 0 } }; }
    return undefined;
  }, { query: `?job=${job.id}`, ...options });
  await page.locator('.annotation-span').first().waitFor();
  return { page, errors, rejected };
}

const tip = page => page.locator('#tooltip');
const switchTo = (page, name) => tip(page).getByRole('group', { name: 'Tags on these words' }).getByRole('button', { name, exact: true });

async function conceptUnderAnIndividualCanBeRemoved(browser, options) {
  const { page, errors, rejected } = await open(browser, options);
  await page.locator('#annotatedText').getByText('Missouri', { exact: true }).last().click();
  assert.match(await tip(page).innerText(), /State of Missouri/);
  assert.equal(await switchTo(page, 'Individual').getAttribute('aria-pressed'), 'true');
  await switchTo(page, 'Concept').click();
  assert.ok(await tip(page).isVisible(), 'switching closed the popover');
  assert.equal(await switchTo(page, 'Concept').getAttribute('aria-pressed'), 'true');
  assert.equal(await page.evaluate(() => document.activeElement.textContent), 'Concept');
  await tip(page).locator('[data-remove-tag]').click();
  await tip(page).getByRole('button', { name: 'Remove', exact: true }).click();
  await page.waitForTimeout(200);
  assert.deepEqual(rejected, ['c1']);
  assert.deepEqual(errors, []);
}

const worksOnAPhone = browser => conceptUnderAnIndividualCanBeRemoved(browser, { viewport: { width: 390, height: 844 } });

async function conceptAroundAPropertyCanBeReached(browser) {
  const { page, errors } = await open(browser);
  await page.locator('.property-span').first().click();
  await switchTo(page, 'Concept').click();
  assert.equal(await tip(page).locator('[data-remove-tag]').count(), 1);
  await switchTo(page, 'Property').click();
  assert.match(await tip(page).innerText(), /repairs/);
  assert.deepEqual(errors, []);
}

async function singleTagHasNoSwitch(browser) {
  const { page } = await open(browser);
  await page.locator('.annotation-span[data-ann-id="c2"]').click();
  assert.ok(await tip(page).isVisible());
  assert.equal(await tip(page).locator('.tooltip-kinds').count(), 0);
}

async function keyboardReachesTheSwitch(browser) {
  const { page, errors } = await open(browser);
  await page.locator('.individual-span').first().focus();
  await page.keyboard.press('Enter');
  assert.equal(await page.evaluate(() => document.activeElement.textContent), 'Individual');
  await page.keyboard.press('Shift+Tab');
  await page.keyboard.press('Enter');
  assert.equal(await tip(page).locator('[data-remove-tag]').count(), 1);
  await page.keyboard.press('Escape');
  assert.equal(await page.evaluate(() => document.activeElement.dataset.annId), 'c1');
  assert.deepEqual(errors, []);
}

async function buttonsAreLargeEnoughToTap(browser) {
  for (const viewport of [{ width: 1280, height: 900 }, { width: 390, height: 844 }]) {
    const { page } = await open(browser, { viewport });
    await page.locator('.individual-span').first().click();
    await switchTo(page, 'Concept').click();
    const buttons = await tip(page).locator('.tooltip-dismiss-btn').evaluateAll(all => all.map(button => {
      const { width, height } = button.getBoundingClientRect();
      return { name: button.textContent, width, height };
    }));
    assert.ok(buttons.length >= 3, 'the switch or the remove button is missing');
    assert.deepEqual(buttons.filter(({ width, height }) => width < 24 || height < 24), []);
  }
}

run({ buttonsAreLargeEnoughToTap, conceptUnderAnIndividualCanBeRemoved, worksOnAPhone, conceptAroundAPropertyCanBeReached, singleTagHasNoSwitch, keyboardReachesTheSwitch });
