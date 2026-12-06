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
    assert.equal(await evaluate('document.querySelectorAll("select[name=contest_id]").length'),0);
    const logout_url = await evaluate('[...document.querySelectorAll("a")].find(a => a.textContent.trim() === "Logout").href');
    const viewer_url = await evaluate('document.querySelector("a.jplag-report").href');
    viewer_phase = true;
    await command('Page.navigate', {url:viewer_url});
    await wait_page('document.querySelector("h2")?.textContent.includes("Antiplagiat")');
    assert.equal(await evaluate('/\\bjplag\\b/i.test(document.body.innerText)'),false);
    assert.equal(await evaluate('[...document.querySelectorAll("a")].some(a => a.href.includes("github.com/jplag"))'),false);
    await screenshot('antiplagiat-report',1440);
    const comparison = await evaluate(`document.querySelector('a[href*="/comparison/"]')?.href`);
    if (comparison) {
        await evaluate(`document.querySelector('a[href*="/comparison/"]').click()`);
        await wait_page('document.querySelectorAll(".ejudge-submission").length===2');
        assert.equal(await evaluate('/\\bjplag\\b/i.test(document.body.innerText)'),false);
        assert(new URL(await evaluate('location.href')).searchParams.has('file'));
        await command('Page.reload');
        await wait_page('document.querySelectorAll(".ejudge-submission").length===2');
        await screenshot('antiplagiat-comparison',1440);
    }
    assert.deepEqual(external_requests,[]);
    assert.deepEqual(exceptions,[]);
    await evaluate(`fetch(${JSON.stringify(logout_url)},{credentials:'same-origin',cache:'no-store'}).then(() => true)`);
    await command('Page.reload');
    await wait_page('document.body.innerText.includes("Error") && !document.querySelector(".ejudge-submission")');
    console.log('PASS: protected real report and comparison render as Antiplagiat; no previous brand, repository link or external requests');
} finally {
    socket?.close();
    chrome.kill('SIGTERM');
    await Promise.race([new Promise(resolve => chrome.once('exit', resolve)), setTimeout(3000)]);
    await rm(profile, { recursive: true, force: true });
}
