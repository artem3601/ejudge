/* Copyright (C) 2026 Ejudge fork contributors. */
/* Modified by Artem Mirijanyan. */
/* Distributed under the GNU GPL, version 2 or any later version. */

import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { mkdtemp, readFile, rm, mkdir, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { setTimeout } from 'node:timers/promises';

const [base, job_id, destination] = process.argv.slice(2);
const locale = process.env.EJUDGE_TEST_LOCALE || '0';
const failed_job = process.env.EJUDGE_TEST_FAILED_JOB;
assert(['localhost', '127.0.0.1'].includes(new URL(base).hostname));
assert(/^[0-7][0-9A-HJKMNP-TV-Z]{25}$/.test(job_id));
assert(['0', '1'].includes(locale));
if (failed_job) assert(/^[0-7][0-9A-HJKMNP-TV-Z]{25}$/.test(failed_job));
const profile = await mkdtemp(join(tmpdir(), 'ejudge-jplag-browser-'));
const chrome = spawn(process.env.EJUDGE_TEST_CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', [
    '--headless', '--disable-gpu', '--no-first-run', '--no-default-browser-check',
    `--user-data-dir=${profile}`, '--remote-debugging-port=0', 'about:blank'
], { stdio: 'ignore' });
let socket;
let next_id = 0;
let viewer_phase = false;
const pending = new Map();
const external_requests = [];
const exceptions = [];

async function command(method, params = {}) {
    const id = ++next_id;
    let timer;
    const response = await new Promise((resolve, reject) => {
        timer = globalThis.setTimeout(() => reject(new Error('Browser command timed out: ' + method)), 20000);
        pending.set(id, resolve);
        socket.send(JSON.stringify({ id, method, params }));
    });
    globalThis.clearTimeout(timer);
    pending.delete(id);
    if (response.error) throw new Error(method + ': ' + response.error.message);
    return response.result;
}

async function evaluate(expression) {
    const result = await command('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true });
    if (result.exceptionDetails) throw new Error('Browser evaluation failed');
    return result.result.value;
}

async function wait_page(expression) {
    for (let attempt = 0; attempt < 150; ++attempt) {
        try {
            if (await evaluate(`document.readyState === 'complete' && (${expression})`)) return;
        } catch { /* Navigation replaces the execution context. */ }
        await setTimeout(100);
    }
    throw new Error('Expected browser state not reached: ' + await evaluate('document.body.innerText.slice(0, 400)'));
}

async function screenshot(name, width) {
    await command('Emulation.setDeviceMetricsOverride', { width, height: 1000, deviceScaleFactor: 1, mobile: false });
    await evaluate('document.fonts.ready.then(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))))');
    const { data } = await command('Page.captureScreenshot', { format: 'png' });
    await writeFile(join(destination, name + '-' + width + '.png'), Buffer.from(data, 'base64'));
    return evaluate('document.documentElement.scrollWidth <= innerWidth');
}

try {
    let port;
    for (let i = 0; i < 100; ++i) {
        try { [port] = (await readFile(join(profile, 'DevToolsActivePort'), 'utf8')).split('\n'); break; }
        catch { await setTimeout(100); }
    }
    assert(port);
    const pages = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
    socket = new WebSocket(pages.find(page => page.type === 'page').webSocketDebuggerUrl);
    await new Promise((resolve, reject) => {
        socket.addEventListener('open', resolve, { once: true });
        socket.addEventListener('error', reject, { once: true });
    });
    socket.addEventListener('message', ({ data }) => {
        const message = JSON.parse(data);
        if (message.id) pending.get(message.id)?.(message);
        if (viewer_phase && message.method === 'Network.requestWillBeSent') {
            const url = new URL(message.params.request.url);
            if (['http:', 'https:'].includes(url.protocol) && url.origin !== new URL(base).origin) external_requests.push(url.origin);
        }
        if (viewer_phase && message.method === 'Runtime.exceptionThrown') exceptions.push(message.params.exceptionDetails.text);
    });
    await command('Page.enable');
    await command('Network.enable');
    await command('Runtime.enable');
    await mkdir(destination, { recursive: true });
    await command('Page.navigate', { url: base + '/new-master?contest_id=1&locale_id=' + locale });
    await wait_page('document.querySelector("input[name=password]")');
    await evaluate(`(() => {
        const input = document.querySelector('input[name=password]');
        input.value = 'ejudge';
        input.form.elements.login.value = 'ejudge';
        input.form.querySelector('input[type=submit],button[type=submit]').click();
    })()`);
    await wait_page('location.search.includes("SID=")');
    await evaluate('[...document.querySelectorAll("a")].find(a => a.textContent.includes("Antiplagiat")).click()');
    await wait_page('document.querySelector("input[name=run_ids]")');
    assert.equal(await evaluate('document.querySelector("h1").textContent.includes("Antiplagiat")'), true);
    assert.equal(await evaluate('document.querySelectorAll("select[name^=parser_]").length'), 0);
    assert.equal(await evaluate('document.querySelectorAll("input[name^=language_]").length >= 3'), true);
    assert.equal(await evaluate('document.body.innerText.includes("Best submissions use Ejudge")'), false);
    assert.equal(await evaluate('document.body.innerText.includes("Languages come from this contest")'), false);
    await evaluate('document.getElementById("jplag-short-programs").click()');
    assert.equal(await evaluate('document.querySelector("input[name=minimum_tokens]").value'), '5');
    await evaluate(`(() => {
        document.getElementById('jplag-main-filter').dataset.filter = 'status == OK';
        document.getElementById('jplag-main-filter').click();
    })()`);
    assert.equal(await evaluate('document.querySelector("input[name=filter_expr]").value'), 'status == OK');
    await evaluate(`[...document.querySelectorAll('a')].find(a => a.textContent === ${JSON.stringify(job_id)}).click()`);
    await wait_page('document.querySelector("a.jplag-report")');
    assert.equal(await evaluate(`document.body.innerText.includes(${JSON.stringify(locale === '1' ? 'Как читать отчёты' : 'How to read reports')})`), true);
    const review_pair = await evaluate(`(() => {
        const form = document.querySelector('#jplag-review form');
        const first = [...form.elements.first_run.options].find(option => option.value);
        const second = [...form.elements.second_run.options].find(option => option.value
            && option.dataset.group === first.dataset.group && option.dataset.userId !== first.dataset.userId);
        if (!second) throw new Error('The review fixture needs two authors');
        form.elements.first_run.value = first.value;
        form.elements.first_run.dispatchEvent(new Event('change'));
        const invalid = [...form.elements.second_run.options].filter(option => option.value
            && (option.dataset.group !== first.dataset.group || option.dataset.userId === first.dataset.userId));
        if (!invalid.every(option => option.disabled)) throw new Error('Invalid review partners are selectable');
        if (second.disabled) throw new Error('Valid review partner is unavailable');
        form.elements.second_run.value = second.value;
        return {first: first.value, second: second.value, label: first.textContent};
    })()`);
    assert(review_pair.label.includes('jplag_one') && review_pair.label.includes('UID') && review_pair.label.includes('A'));
    const review_comment = "Browser review: 'pair' & jury";
    await evaluate(`(() => {
        const form = document.querySelector('#jplag-review form');
        form.elements.comment.value = ${JSON.stringify(review_comment)};
        form.querySelector('button[type=submit]').click();
    })()`);
    await wait_page(`document.querySelector('button.jplag-edit-review[data-first="${review_pair.first}"][data-second="${review_pair.second}"]')?.dataset.comment === ${JSON.stringify(review_comment)}`);
    await evaluate(`document.querySelector('button.jplag-edit-review[data-first="${review_pair.first}"][data-second="${review_pair.second}"]').click()`);
    assert.deepEqual(await evaluate(`(() => {
        const form = document.querySelector('#jplag-review form');
        return [form.elements.first_run.value, form.elements.second_run.value, form.elements.comment.value];
    })()`), [review_pair.first, review_pair.second, review_comment]);
    await evaluate(`(() => {
        const form = document.querySelector('#jplag-review form');
        form.elements.comment.value += ' edited';
        form.querySelector('button[type=submit]').click();
    })()`);
    await wait_page(`document.querySelector('button.jplag-edit-review[data-first="${review_pair.first}"][data-second="${review_pair.second}"]')?.dataset.comment === ${JSON.stringify(review_comment + ' edited')}`);
    for (const width of [1440, 1024, 768, 390, 320]) {
        const fits = await screenshot('jplag-jury', width);
        assert(fits, 'JPlag jury page overflows at width ' + width);
        await evaluate('document.querySelector("#jplag-review").scrollIntoView({block: "center"})');
        assert(await screenshot('jplag-review', width), 'Review controls overflow at width ' + width);
        await evaluate('scrollTo(0, 0)');
    }
    await evaluate(`(() => {
        document.querySelector('button.jplag-edit-review[data-first="${review_pair.first}"][data-second="${review_pair.second}"]').click();
        const form = document.querySelector('#jplag-review form');
        form.elements.reviewed.checked = false;
        form.querySelector('button[type=submit]').click();
    })()`);
    await wait_page(`document.querySelector('#jplag-review') && !document.querySelector('button.jplag-edit-review[data-first="${review_pair.first}"][data-second="${review_pair.second}"]')`);
    const viewer_url = await evaluate('document.querySelector("a.jplag-report").href');
    assert.equal(new URL(viewer_url).pathname, '/ejudge/jplag/');
    assert.equal(new URL(new URL(viewer_url).searchParams.get('file')).origin, new URL(base).origin);
    const metadata_url = new URL(new URL(viewer_url).searchParams.get('file'));
    metadata_url.searchParams.set('metadata', '1');
    const metadata = await evaluate(`fetch(${JSON.stringify(metadata_url.href)}, {cache: 'no-store'}).then(response => response.json())`);
    if (failed_job) {
        const failed_url = new URL(await evaluate('location.href'));
        failed_url.searchParams.set('job_id', failed_job);
        await command('Page.navigate', { url: failed_url.href });
        await wait_page('document.querySelector(".jplag-diagnostic")');
        for (const width of [1440, 768, 390, 320]) {
            assert(await screenshot('jplag-diagnostics', width), 'Diagnostics overflow at width ' + width);
        }
    }
    viewer_phase = true;
    await command('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false });
    await command('Page.navigate', { url: viewer_url });
    await wait_page('document.body.innerText.includes("jplag_one") && document.querySelector("a[href*=\\"/comparison/\\"]")');
    const own_pair = await evaluate(`[...document.querySelectorAll('a[href*="/comparison/"]')].some(a =>
        a.pathname.includes('/run_000000/run_000001') || a.pathname.includes('/run_000001/run_000000'))`);
    assert.equal(own_pair, false, 'Same-participant comparisons must be excluded');
    if (metadata.runs.length === 3 && metadata.runs.some(run => run.run_id === 0)) {
        assert.equal(await evaluate('document.querySelectorAll("a[href*=\\"/comparison/\\"]").length'), 2);
    }
    await screenshot('jplag-viewer', 1440);
    await evaluate('document.querySelector("a[href*=\\"/comparison/\\"]").click()');
    await wait_page('location.pathname.includes("/comparison/") && document.body.innerText.includes("common_template")');
    await wait_page('document.querySelectorAll(".ejudge-submission").length === 2');
    const identities = await evaluate(`[...document.querySelectorAll('.ejudge-submission')].map(card => ({
        run: card.dataset.runId, user: card.dataset.userId, text: card.innerText,
        source: card.querySelector('a').href
    }))`);
    assert.notEqual(identities[0].run, identities[1].run);
    assert.notEqual(identities[0].user, identities[1].user);
    assert(identities.every(item => item.text.includes('GNU C++') && item.text.includes('OK') && new URL(item.source).origin === new URL(base).origin));
    await screenshot('jplag-comparison', 1440);
    for (const width of [768, 390, 320]) {
        await screenshot('jplag-comparison', width);
        const cards_fit = await evaluate(`[...document.querySelectorAll('.ejudge-submission')].every(card =>
            card.getBoundingClientRect().right <= innerWidth && card.scrollWidth <= card.clientWidth)`);
        assert(cards_fit, 'Submission identity overflows at width ' + width);
    }
    const own_url = new URL(viewer_url);
    const left = metadata.runs[0];
    const right = metadata.runs.find(run => run.run_id !== left.run_id && run.user_id === left.user_id) || left;
    own_url.pathname += 'comparison/' + left.submission_id + '/' + right.submission_id;
    await command('Page.navigate', { url: own_url.href });
    await wait_page('document.body.innerText.includes("excluded") || document.body.innerText.includes("исключены")');
    assert.equal(await evaluate('document.querySelectorAll(".ejudge-submission").length'), 0);
    assert(new URL(await evaluate('location.href')).searchParams.has('file'));
    assert.deepEqual(external_requests, [], 'Viewer must work without requests to third-party services');
    assert.deepEqual(exceptions, [], 'Viewer must not raise JavaScript exceptions');
    console.log('PASS: jury review selection/save/edit/unmark, responsive controls and genuine protected Viewer comparisons');
} finally {
    socket?.close();
    chrome.kill('SIGTERM');
    await Promise.race([new Promise(resolve => chrome.once('exit', resolve)), setTimeout(3000)]);
    await rm(profile, { recursive: true, force: true });
}
