// Driven by backend/tests/test_long_documents_browser.py.
const assert = require('node:assert/strict');
const { openApp, makeTag, run } = require('./page_harness.cjs');

// Compare two sizes on the same machine, so the result does not depend on its speed:
// four times the text takes about 4 times as long when work grows with length, 16 when it squares.
async function renderTimeGrowsWithLength(browser) {
  const { page, errors } = await openApp(browser, () => undefined);
  const growth = await page.evaluate(() => {
    const sentence = 'The court granted the motion to dismiss the claim and denied the motion for judgment. ';
    const words = ['court', 'granted', 'motion', 'dismiss', 'claim', 'denied', 'judgment'];
    const seconds = copies => {
      const text = sentence.repeat(copies);
      const tags = [];
      for (let copy = 0; copy < copies; copy += 1) {
        for (const word of words) {
          const start = copy * sentence.length + sentence.indexOf(word);
          tags.push({
            id: `${word}${copy}`, state: 'confirmed', span: { start, end: start + word.length, text: word },
            concepts: [{ folio_iri: `https://example.org/${word}`, folio_label: word, confidence: 0.9, branches: ['Event'] }],
          });
        }
      }
      const begin = performance.now();
      renderAnnotatedText(text, tags, [], []);
      if (document.querySelectorAll('#annotatedText .annotation-span').length !== tags.length) throw new Error('tags are missing');
      return performance.now() - begin;
    };
    seconds(700);
    const short = Math.min(seconds(700), seconds(700), seconds(700));
    return seconds(2800) / short;
  });
  assert.ok(growth < 9, `four times the text took ${growth.toFixed(1)} times as long`);
  assert.deepEqual(errors, []);
}

// While a long document streams in, the page needs time between rebuilds to answer the user.
async function streamingLeavesTimeForTheUser(browser) {
  const { page } = await openApp(browser, () => undefined);
  const busy = await page.evaluate(async () => {
    let spent = 0;
    window._rerenderAnnotatedTextNow = () => {
      const begin = performance.now();
      while (performance.now() - begin < 100);
      spent += performance.now() - begin;
    };
    const begin = performance.now();
    while (performance.now() - begin < 2500) {
      rerenderAnnotatedText();
      await new Promise(resolve => setTimeout(resolve, 5));
    }
    return spent / (performance.now() - begin);
  });
  assert.ok(busy > 0, 'nothing was drawn');
  // One change after a quiet spell is drawn at once.
  const wait = await page.evaluate(async () => {
    await new Promise(resolve => setTimeout(resolve, 700));
    const begin = performance.now();
    return new Promise(resolve => {
      window._rerenderAnnotatedTextNow = () => resolve(performance.now() - begin);
      rerenderAnnotatedText();
    });
  });
  assert.ok(wait < 250, `a single change waited ${Math.round(wait)} ms`);
  assert.ok(busy < 0.4, `rebuilding took ${Math.round(busy * 100)}% of the time`);
}

async function overlappingTagsKeepTheirOrder(browser) {
  const { page } = await openApp(browser, () => undefined);
  const text = 'The motion to dismiss the claim was granted.';
  const tags = ['motion to dismiss', 'motion', 'dismiss', 'dismiss the claim', 'granted.'].map((words, i) => makeTag(text, words, `t${i}`, [`Label ${i}`]));
  const drawn = await page.evaluate(([text, tags]) => {
    renderAnnotatedText(text, tags, [], []);
    document.querySelectorAll('#annotatedText .multi-branch-badge').forEach(badge => badge.remove());
    return [document.getElementById('annotatedText').textContent,
      [...document.querySelectorAll('#annotatedText .annotation-span')].map(el => [el.textContent, el.dataset.annIds || el.dataset.annId])];
  }, [text, tags]);
  assert.equal(drawn[0], text);
  assert.deepEqual(drawn[1].map(([words]) => words), ['motion', ' to ', 'dismiss', ' the claim', 'granted.']);
  assert.deepEqual(drawn[1].map(([, ids]) => ids.match(/t\d/g)), [['t0', 't1'], ['t0'], ['t0', 't3', 't2'], ['t3'], ['t4']]);
}

run({ renderTimeGrowsWithLength, streamingLeavesTimeForTheUser, overlappingTagsKeepTheirOrder });
