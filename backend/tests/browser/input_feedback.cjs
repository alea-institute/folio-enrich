// Driven by backend/tests/test_input_feedback_browser.py.
const assert = require('node:assert/strict');
const { ORIGIN, openApp, makeJob, run } = require('./page_harness.cjs');

const JOB = '22222222-2222-4222-8222-222222222222';
const pdf = name => ({ name, mimeType: 'application/pdf', buffer: Buffer.from('%PDF-1.4 stub') });
const txt = (name, content) => ({ name, mimeType: 'text/plain', buffer: Buffer.from(content) });

async function open(browser, extract, extra = () => undefined, options) {
  const app = await openApp(browser, call => {
    if (call.path === '/enrich/extract') return extract(call.body.filename, call);
    return extra(call);
  }, options);
  const { page } = app;
  await app.settled();
  return {
    ...app,
    box: page.locator('#docInput'),
    upload: file => page.locator('#fileInput').setInputFiles(file),
    says: text => page.getByText(text).first().waitFor(),
    submitted: () => app.requests.filter(call => call.method === 'POST' && call.path === '/enrich'),
  };
}

const extracted = name => ({ json: { text: `Text of ${name}`, format: 'pdf', filename: name } });

// The user's text stays, the reason is on screen, and the job is not named after the failed file.
async function failedUploadSaysWhy(browser) {
  const app = await open(browser,
    () => ({ status: 422, json: { detail: 'Could not extract text: broken file' } }),
    ({ method, path }) => method === 'POST' && path === '/enrich' ? { status: 500, json: { detail: 'stop' } } : undefined);
  await app.box.fill('My own text');
  await app.upload(pdf('broken.pdf'));
  await app.says('Could not load broken.pdf: Could not extract text: broken file. The text below was kept.');
  assert.equal(await app.box.inputValue(), 'My own text');
  await app.page.evaluate(() => { _llmBannerDismissed = true; });
  await app.page.locator('#enrichBtn').click();
  await app.settled();
  assert.equal(app.submitted()[0].body.filename, undefined);
  assert.deepEqual(app.errors, []);
}

async function droppedConnectionSaysWhy(browser) {
  const app = await open(browser, () => 'abort');
  await app.upload(pdf('brief.pdf'));
  await app.says('Could not load brief.pdf: the server could not be reached.');
}

async function emptyFileSaysSo(browser) {
  const app = await open(browser, () => ({ json: { text: '  \n' } }));
  await app.box.fill('My own text');
  await app.upload(txt('blank.txt', ' \n'));
  await app.says('Could not load blank.txt: no text found in the file.');
  await app.upload(pdf('scan.pdf'));
  await app.says('Could not load scan.pdf: no text found in the file.');
  assert.equal(await app.box.inputValue(), 'My own text');
}

async function emptyEnrichSaysSo(browser) {
  const app = await open(browser, extracted);
  await app.page.locator('#enrichBtn').click();
  await app.says('Paste text or upload a file first.');
  assert.equal(await app.page.evaluate(() => document.activeElement.id), 'docInput');
  await app.box.pressSequentially('a');
  assert.equal(await app.page.locator('#inputNotice').textContent(), '');
}

async function lastUploadWins(browser) {
  let releaseSlow;
  const slow = new Promise(resolve => { releaseSlow = resolve; });
  const app = await open(browser, async name => { if (name === 'slow.pdf') await slow; return extracted(name); });
  await app.upload(pdf('slow.pdf'));
  await app.upload(pdf('fast.pdf'));
  await app.page.waitForFunction(() => document.getElementById('docInput').value === 'Text of fast.pdf');
  releaseSlow();
  await app.settled();
  assert.equal(await app.box.inputValue(), 'Text of fast.pdf');
  assert.equal(await app.page.evaluate(() => uploadedFilename), 'fast.pdf');
}

async function enrichWaitsForUpload(browser) {
  let release;
  const gate = new Promise(resolve => { release = resolve; });
  const app = await open(browser, async name => { await gate; return extracted(name); });
  await app.box.fill('Old text');
  await app.upload(pdf('new.pdf'));
  await app.says('Reading new.pdf…');
  await app.page.locator('#enrichBtn').click();
  await app.says('Still reading new.pdf. Enrich when it has loaded.');
  release();
  await app.says('Loaded new.pdf');
  assert.equal(await app.box.inputValue(), 'Text of new.pdf');
  assert.equal(app.submitted().length, 0);
}

async function typingDuringUploadIsKept(browser) {
  let release;
  const gate = new Promise(resolve => { release = resolve; });
  const app = await open(browser, async name => { await gate; return extracted(name); });
  await app.upload(pdf('new.pdf'));
  await app.box.fill('Typed meanwhile');
  release();
  await app.says('Could not load new.pdf: the text below changed while the file was read.');
  assert.equal(await app.box.inputValue(), 'Typed meanwhile');
}

async function clearCancelsUpload(browser) {
  let release;
  const gate = new Promise(resolve => { release = resolve; });
  const app = await open(browser, async name => { await gate; return extracted(name); });
  await app.upload(pdf('new.pdf'));
  await app.page.getByRole('button', { name: 'Clear', exact: true }).first().click();
  release();
  await app.settled();
  assert.equal(await app.box.inputValue(), '');
}

async function sameFileLoadsAgain(browser) {
  const app = await open(browser, extracted);
  await app.upload(txt('memo.txt', 'Memo text'));
  await app.page.waitForFunction(() => document.getElementById('docInput').value === 'Memo text');
  assert.equal(await app.page.locator('#fileInput').evaluate(el => el.files.length), 0);
}

async function keyboardOpensFilePicker(browser) {
  for (const key of ['Enter', 'Space']) {
    const app = await open(browser, extracted);
    app.page.on('filechooser', () => {});  // starts interception now; waitForEvent alone races the key press
    await app.page.getByRole('button', { name: /Drop a file here or click to upload/ }).focus();
    const chooser = app.page.waitForEvent('filechooser');
    await app.page.keyboard.press(key);
    await chooser;
  }
}

async function rejectedRequestIsReadable(browser) {
  const app = await open(browser, extracted, ({ method, path }) => method === 'POST' && path === '/enrich'
    ? { status: 422, json: { detail: [{ loc: ['body', 'content'], msg: 'Text is too long' }] } } : undefined);
  await app.page.evaluate(() => { _llmBannerDismissed = true; });
  await app.box.fill('Some text');
  await app.page.locator('#enrichBtn').click();
  await app.says('Error: Text is too long');
}

function dropOn(page, selector, files) {
  return page.locator(selector).evaluate((el, items) => {
    const dataTransfer = new DataTransfer();
    for (const { name, bytes } of items) dataTransfer.items.add(new File([new Uint8Array(bytes)], name));
    const event = new DragEvent('drop', { bubbles: true, cancelable: true, dataTransfer });
    el.dispatchEvent(event);
    return event.defaultPrevented;
  }, files);
}

async function strayDropsKeepThePage(browser) {
  const app = await open(browser, extracted);
  const note = { name: 'note.txt', bytes: [...Buffer.from('Note')] };
  assert.equal(await dropOn(app.page, '#tab-annotated', [note]), true, 'the browser would open the file');
  await app.says('To upload a file, drop it on the upload box.');
  await dropOn(app.page, '#uploadZone', [note, note]);
  await app.says('Upload one file at a time.');
  await dropOn(app.page, '#docInput', [note]);
  await app.says('Loaded note.txt');
  assert.equal(await app.box.inputValue(), 'Note');
}

async function unreadableTypesAreRefused(browser) {
  const app = await open(browser, extracted);
  await dropOn(app.page, '#uploadZone', [{ name: 'photo.png', bytes: [137, 80, 78, 71, 13, 10, 26, 10, 0, 0, 0, 13] }]);
  await app.says('Could not load photo.png: this file type is not supported.');
  assert.equal(await app.box.inputValue(), '');
}

async function windowsTextKeepsItsQuotes(browser) {
  const app = await open(browser, extracted);
  await app.upload({ name: 'old.txt', mimeType: 'text/plain', buffer: Buffer.from([0x93, 0x4c, 0x65, 0x73, 0x73, 0x6f, 0x72, 0x94]) });
  await app.says('Loaded old.txt');
  assert.equal(await app.box.inputValue(), '“Lessor”');
  await app.upload({ name: 'wide.txt', mimeType: 'text/plain', buffer: Buffer.from('\ufeffLessee', 'utf16le') });
  await app.says('Loaded wide.txt');
  assert.equal(await app.box.inputValue(), 'Lessee');
}

async function uploadLeavesTheDemo(browser) {
  const demo = makeJob(JOB, 'Demo text');
  const app = await open(browser, extracted);
  await app.page.evaluate(job => {
    isDemoMode = true; currentDemoSlug = 'demo'; currentJob = job;
    document.getElementById('annotatedText').innerHTML = 'Demo text';
  }, demo);
  await app.upload(txt('mine.txt', 'Mine'));
  await app.page.waitForFunction(() => document.getElementById('docInput').value === 'Mine');
  assert.equal(await app.page.evaluate(() => isDemoMode), false);
  assert.equal(await app.page.locator('#annotatedText').textContent(), '');
}

async function failedUploadSaysWhatToDo(browser) {
  let answer = { json: { text: ' ' } };
  const app = await open(browser, () => answer);
  await app.upload(pdf('scan.pdf'));
  await app.says('Could not load scan.pdf: no text found in the file. If it is a scan, run text recognition (OCR) on it, then upload it again.');
  await app.upload(txt('blank.txt', ' '));
  await app.says('Could not load blank.txt: no text found in the file. Upload another file or paste the text.');
  await app.upload({ name: 'photo.png', mimeType: 'image/png', buffer: Buffer.from([137, 80, 0, 0]) });
  await app.says('Could not load photo.png: this file type is not supported. Save it as PDF, DOCX, or TXT, then upload it again.');
  answer = { status: 422, json: { detail: 'Could not extract text: broken file' } };
  await app.upload(pdf('broken.pdf'));
  await app.says('Could not load broken.pdf: Could not extract text: broken file. Upload it again, or paste its text.');
  answer = 'abort';
  await app.upload(pdf('brief.pdf'));
  await app.says('Could not load brief.pdf: the server could not be reached. Check your connection, then upload it again.');
}

async function failedRunSaysWhatToDo(browser) {
  let answer;
  const app = await open(browser, extracted, ({ method, path }) => method === 'POST' && path === '/enrich' ? answer : undefined);
  await app.page.evaluate(() => { _llmBannerDismissed = true; });
  await app.box.fill('Tenant pays rent.');
  for (const [reply, message] of [
    ['abort', 'Error: the server could not be reached. Check your connection, then try again.'],
    [{ status: 502, contentType: 'text/html', body: '<h1>Bad gateway</h1>' }, 'Error: the server answered 502. Try again in a minute.'],
    [{ status: 429, json: { detail: 'Too many requests.' } }, 'Error: Too many requests. Try again in a minute.'],
    [{ status: 422, json: { detail: 'Text is too long' } }, 'Error: Text is too long'],
  ]) {
    answer = reply;
    await app.page.locator('#enrichBtn').click();
    await app.page.waitForFunction(text => document.getElementById('statusText').textContent === text, message, { timeout: 3000 })
      .catch(async () => assert.equal(await app.page.locator('#statusText').innerText(), message));
    assert.equal(await app.box.inputValue(), 'Tenant pays rent.');
  }
}

async function failedExportSaysWhatToDo(browser) {
  const job = makeJob(JOB, 'Tenant pays rent.');
  let answer;
  const app = await open(browser, extracted, ({ path }) => path === `/enrich/${JOB}` ? { json: job } : path.endsWith('/export') ? answer : undefined, { query: `?job=${JOB}` });
  const said = [];
  app.page.on('dialog', dialog => { said.push(dialog.message()); void dialog.accept(); });
  for (answer of ['abort', { status: 502, contentType: 'text/html', body: 'x' }, { status: 404, json: { detail: 'Job not found' } }]) {
    await app.page.evaluate(() => exportFormat('json', '.json'));
    await app.page.waitForTimeout(100);
  }
  assert.deepEqual(said, [
    'Export failed: the server could not be reached. Check your connection, then try again.',
    'Export failed: the server answered 502. Try again in a minute.',
    'Export failed: Job not found',
  ]);
}

const UNREAD = 'Page 2 of 3 gave no text. It holds an image and may need text recognition (OCR).';
const partlyRead = name => ({ json: { ...extracted(name).json, notices: [UNREAD, 'Second sentence.'] } });
const unread = page => page.getByRole('status').filter({ hasText: 'Page 2 of 3' });

// The notice names the lost pages, reaches a screen reader, and outlives an edit and a run.
async function unreadPagesAreNamed(browser) {
  const app = await open(browser, partlyRead, ({ method, path }) =>
    method === 'POST' && path === '/enrich' ? { status: 500, json: { detail: 'stop' } } : undefined);
  assert.equal(await app.page.locator('#unreadNotice').getAttribute('role'), 'status');
  await app.upload(pdf('brief.pdf'));
  await app.says('Loaded brief.pdf');
  assert.equal(await unread(app.page).textContent(), `${UNREAD} Second sentence.`);
  const colors = await unread(app.page).evaluate(el => {
    const probe = document.body.appendChild(document.createElement('i'));
    probe.style.color = 'var(--conf-mid)';
    return [getComputedStyle(el).color, getComputedStyle(probe).color];
  });
  assert.equal(colors[0], colors[1]);
  await app.box.press('End');
  await app.box.pressSequentially(' more');
  assert.ok(await unread(app.page).isVisible());
  await app.page.evaluate(() => { _llmBannerDismissed = true; });
  await app.page.locator('#enrichBtn').click();
  await app.settled();
  assert.equal(app.submitted().length, 1);
  assert.ok(await unread(app.page).isVisible());
  assert.deepEqual(app.errors, []);
}

// It describes one file's text, so it goes when that text does.
async function unreadNoticeLeavesWithItsText(browser) {
  const app = await open(browser, name => name === 'scan.pdf' ? partlyRead(name) : extracted(name));
  const gone = async () => assert.equal(await app.page.locator('#unreadNotice').textContent(), '');
  const load = async () => { await app.upload(pdf('scan.pdf')); await unread(app.page).waitFor(); };
  await gone();
  await load();
  await app.upload(pdf('whole.pdf'));
  await app.says('Loaded whole.pdf');
  await gone();
  await load();
  await app.box.fill('');
  await gone();
  await load();
  await app.box.press('ControlOrMeta+a');
  await app.box.pressSequentially('Mine');
  await gone();
  await load();
  await app.page.getByRole('button', { name: 'Clear', exact: true }).first().click();
  await gone();
  await load();
  await app.page.evaluate(() => prefillSample(Object.keys(SAMPLES)[0]));
  await gone();
}

// A file that fails to load keeps the earlier text, so its notice stays too.
async function failedUploadKeepsTheUnreadNotice(browser) {
  const app = await open(browser, name =>
    name === 'scan.pdf' ? partlyRead(name) : { status: 422, json: { detail: 'broken file' } });
  await app.upload(pdf('scan.pdf'));
  await unread(app.page).waitFor();
  await app.upload(pdf('broken.pdf'));
  await app.says('Could not load broken.pdf');
  assert.ok(await unread(app.page).isVisible());
}

// The job carries the notice, so a reload, during the run or after it, and a link show it again.
async function unreadNoticeStaysWithTheJob(browser) {
  const other = '33333333-3333-4333-8333-333333333333';
  const text = extracted('scan.pdf').json.text;
  const jobs = { [JOB]: { ...makeJob(JOB, text), status: 'matching' }, [other]: makeJob(other, 'Another text.') };
  const app = await open(browser, partlyRead, ({ method, path }) => {
    if (method === 'POST' && path === '/enrich') return { status: 202, json: { job_id: JOB, status: 'pending' } };
    if (path === `/enrich/${JOB}/stream`) return 'abort';
    const id = path.split('/')[2];
    return path === `/enrich/${id}` && jobs[id] ? { json: jobs[id] } : undefined;
  });
  await app.page.evaluate(() => { _llmBannerDismissed = true; });
  await app.upload(pdf('scan.pdf'));
  await unread(app.page).waitFor();
  await app.page.locator('#enrichBtn').click();
  await app.page.waitForFunction(id => currentJobId === id, JOB);
  const [sent] = app.submitted();
  assert.deepEqual(sent.body.notices, [UNREAD, 'Second sentence.']);

  await app.page.reload();
  await unread(app.page).waitFor();
  jobs[JOB] = makeJob(JOB, text);
  jobs[JOB].input.notices = sent.body.notices;
  await app.page.goto(`${ORIGIN}/?job=${JOB}`);
  await app.page.waitForFunction(id => currentJob?.id === id, JOB);
  assert.equal(await unread(app.page).textContent(), `${UNREAD} Second sentence.`);
  await app.page.evaluate(() => forgetRun());
  await app.page.goto(`${ORIGIN}/`);
  await app.page.waitForFunction(id => currentJob?.id === id, JOB);
  assert.ok(await unread(app.page).isVisible());
  await app.page.goto(`${ORIGIN}/?job=${other}`);
  await app.page.waitForFunction(id => currentJob?.id === id, other);
  assert.equal(await app.page.locator('#unreadNotice').textContent(), '');
}

// A job on screen, a newer file in the box: an edit saves both, and a reload shows the file's own notice.
async function unreadNoticeStaysWithANewerFile(browser) {
  const job = makeJob(JOB, 'An older text.');
  const app = await open(browser, partlyRead, ({ path }) => path === `/enrich/${JOB}` ? { json: job } : undefined);
  await app.page.goto(`${ORIGIN}/?job=${JOB}`);
  await app.page.waitForFunction(id => currentJob?.id === id, JOB);
  await app.upload(pdf('scan.pdf'));
  await unread(app.page).waitFor();
  await app.page.evaluate(() => cacheEdit());
  await app.page.goto(`${ORIGIN}/`);
  await app.page.waitForFunction(id => currentJob?.id === id, JOB);
  assert.equal(await app.page.locator('#docInput').inputValue(), 'Text of scan.pdf');
  assert.equal(await app.page.locator('#unreadNotice').textContent(), `${UNREAD} Second sentence.`);
}

run({
  failedUploadSaysWhy, droppedConnectionSaysWhy, emptyFileSaysSo, emptyEnrichSaysSo, lastUploadWins,
  enrichWaitsForUpload, typingDuringUploadIsKept, clearCancelsUpload, sameFileLoadsAgain, keyboardOpensFilePicker,
  rejectedRequestIsReadable, strayDropsKeepThePage, unreadableTypesAreRefused, windowsTextKeepsItsQuotes,
  uploadLeavesTheDemo, unreadPagesAreNamed,
  unreadNoticeLeavesWithItsText, failedUploadKeepsTheUnreadNotice, unreadNoticeStaysWithTheJob, unreadNoticeStaysWithANewerFile, failedUploadSaysWhatToDo, failedRunSaysWhatToDo, failedExportSaysWhatToDo });
