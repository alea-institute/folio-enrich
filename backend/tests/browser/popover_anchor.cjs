// Driven by backend/tests/test_popover_anchor_browser.py.
const assert = require('node:assert/strict');
const { openApp, run } = require('./page_harness.cjs');

async function openPopover(browser, viewport) {
  const app = await openApp(browser, ({ path }) => (path.startsWith('/concepts/_') ? { status: 404, json: {} } : undefined), { query: '?demo=motion', viewport });
  const { page } = app;
  await page.locator('.annotation-span').first().waitFor();
  await app.settled();
  const span = page.locator('.annotation-span[data-multi-count="1"]:not(:has(*)):not(.individual-span *)').nth(8);
  await span.click();
  await page.locator('#tooltip.visible').waitFor();
  // The detail panel slides in beside the text.
  await page.waitForTimeout(700);
  // Gaps between the popover and its words: across from the words, and above or below them.
  const gaps = async () => {
    const [word, popover] = [await span.boundingBox(), await page.locator('#tooltip').boundingBox()];
    return {
      across: Math.max(0, popover.x - (word.x + word.width), word.x - (popover.x + popover.width)),
      updown: Math.max(popover.y - (word.y + word.height), word.y - (popover.y + popover.height)),
    };
  };
  return { ...app, span, gaps };
}

const near = ({ across, updown }) => across === 0 && updown >= 0 && updown <= 12;

async function staysBesideWhenThePanelOpens(browser) {
  const { errors, gaps } = await openPopover(browser);
  const found = await gaps();
  assert.ok(near(found), `the popover is ${JSON.stringify(found)} from its words`);
  assert.deepEqual(errors, []);
}

async function followsTheText(browser) {
  const { page, errors, gaps } = await openPopover(browser);
  for (const distance of [30, 60]) {
    await page.locator('#resultBody').evaluate((body, by) => body.scrollBy(0, by), distance);
    await page.waitForTimeout(150);
    assert.ok(near(await gaps()), 'the popover stayed behind when the text scrolled');
  }
  await page.setViewportSize({ width: 1200, height: 900 });
  await page.waitForTimeout(500);
  assert.ok(near(await gaps()), 'the popover stayed behind when the window changed size');
  assert.deepEqual(errors, []);
}

async function noteSurvivesScrolling(browser) {
  const { page, errors } = await openPopover(browser, { width: 390, height: 780 });
  await page.locator('#tooltip [data-rating="down"]').click();
  await page.locator('#tooltipNoteInput').fill('Half a thought');
  await page.locator('#resultBody').evaluate(body => body.scrollBy(0, 2000));
  await page.waitForTimeout(150);
  assert.equal(await page.evaluate(() => document.activeElement.id), 'tooltipNoteInput');
  assert.equal(await page.locator('#tooltipNoteInput').inputValue(), 'Half a thought');
  const box = await page.locator('#tooltip').boundingBox();
  assert.ok(box.y >= 0 && box.y + Math.min(box.height, 700) <= 780, 'the open note left the screen');
  assert.deepEqual(errors, []);
}

run({ staysBesideWhenThePanelOpens, followsTheText, noteSurvivesScrolling });
