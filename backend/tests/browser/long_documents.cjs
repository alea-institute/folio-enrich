// Driven by backend/tests/test_long_documents_browser.py.
const assert = require('node:assert/strict');
const { openApp, makeJob, makeTag, run } = require('./page_harness.cjs');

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

// The stream's last redraw can still be waiting when the finished job arrives.
async function finishedJobOutlastsAWaitingRedraw(browser) {
  const text = 'Smith claimed damages in the court.';
  const id = '11111111-1111-4111-8111-111111111111';
  const [streamed, other] = [makeTag(text, 'damages', 't1', ['Streamed Label']), makeTag(text, 'court', 't2', ['Court'])];
  const finished = makeJob(id, text, { annotations: [makeTag(text, 'damages', 't1', ['Final Label']), other] });
  const { page, errors } = await openApp(browser, ({ method, path }) => {
    if (method === 'POST' && path === '/enrich') return { status: 202, json: { job_id: id, status: 'pending', post_job: null } };
    if (method === 'GET' && path === `/enrich/${id}`) return { json: finished };
  });
  await page.evaluate(() => {
    _llmBannerDismissed = true;
    window.EventSource = class extends EventTarget {
      constructor() { super(); window.stream = this; }
      close() {}
    };
    window.emit = (type, data) => window.stream.dispatchEvent(new MessageEvent(type, { data: JSON.stringify(data) }));
    window.draws = 0;
    const draw = _rerenderAnnotatedTextNow;
    window._rerenderAnnotatedTextNow = () => {
      const begin = performance.now();
      while (performance.now() - begin < 300);
      draw();
      window.draws += 1;
    };
  });
  const label = () => page.evaluate(() => _annotationDataById.t1?.concepts[0].folio_label);
  await page.locator('#docInput').fill(text);
  await page.locator('#enrichBtn').click();
  await page.waitForFunction(() => window.stream);
  await page.evaluate(([text, tag]) => {
    emit('status', { status: 'enriching', canonical_text: text });
    emit('annotation', tag);
  }, [text, streamed]);
  await page.waitForFunction(() => window.draws === 1);
  assert.equal(await label(), 'Streamed Label');
  // The second tag waits about 1200 ms, four times the last draw. The job finishes first.
  await page.evaluate(tag => {
    emit('annotation', tag);
    emit('complete', { status: 'completed', total_annotations: 2 });
  }, other);
  await page.waitForFunction(() => _annotationDataById.t1?.concepts[0].folio_label === 'Final Label');
  await page.waitForTimeout(1800);
  assert.equal(await label(), 'Final Label', 'a waiting redraw painted the streamed tags over the finished job');
  // Later changes still draw.
  await page.evaluate(() => rerenderAnnotatedText());
  await page.waitForFunction(() => window.draws === 2);
  assert.deepEqual(errors, []);
}

// The server sends one event per item. Redrawing a whole list for each one froze the
// page for minutes on a 100-page contract.
async function streamedListsShareOneRedraw(browser) {
  const { page, errors } = await openApp(browser, () => undefined);
  const items = 300;
  const drawn = await page.evaluate(async items => {
    let source;
    window.EventSource = class extends EventTarget {
      constructor() { super(); source = this; }
      close() {}
    };
    startSSE('00000000-0000-4000-8000-000000000001');
    const draws = {};
    for (const name of ['renderTriples', 'renderIndividualsTab', 'renderPropertiesTab']) {
      const draw = window[name];
      draws[name] = 0;
      window[name] = (...args) => { draws[name] += 1; draw(...args); };
    }
    const emit = (type, data) => source.dispatchEvent(new MessageEvent(type, { data: JSON.stringify(data) }));
    for (let i = 0; i < items; i += 1) {
      emit('triple_added', { id: `t${i}`, subject: `Party ${i}`, predicate: 'pays', object: 'Rent' });
      emit('individual_added', { id: `i${i}`, name: `Party ${i}`, class_links: [] });
      emit('property_added', { id: `p${i}`, property_text: 'pays', folio_label: 'pays' });
    }
    emit('triple_removed', { id: 't0' });
    await new Promise(resolve => setTimeout(resolve, 1500));
    return { draws, triples: document.querySelectorAll('.triple-item').length, badge: document.querySelector('[data-tab="triples"]').textContent };
  }, items);
  assert.equal(drawn.triples, items - 1, 'the list lost an item');
  assert.equal(drawn.badge, `Triples (${items - 1})`);
  for (const [name, count] of Object.entries(drawn.draws)) {
    assert.ok(count >= 1 && count <= 5, `${name} ran ${count} times for ${items} items`);
  }
  assert.deepEqual(errors, []);
}

run({ renderTimeGrowsWithLength, streamingLeavesTimeForTheUser, overlappingTagsKeepTheirOrder, finishedJobOutlastsAWaitingRedraw, streamedListsShareOneRedraw });
