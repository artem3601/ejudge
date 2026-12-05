/* Copyright (C) 2026 Ejudge fork contributors. */
/* Modified by Artem Mirijanyan. */
/* Distributed under the GNU GPL, version 2 or any later version. */

import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { mkdtemp, readFile, rm, mkdir, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { setTimeout } from 'node:timers/promises';

const [base, destination, first_run, second_run, other_run] = process.argv.slice(2);
assert(process.env.EJUDGE_TEST_LOGIN && process.env.EJUDGE_TEST_PASSWORD);
assert(['localhost', '127.0.0.1'].includes(new URL(base).hostname));
for (const run of [first_run, second_run, other_run]) assert(/^[0-9]+$/.test(run));
const profile = await mkdtemp(join(tmpdir(), 'ejudge-compare-browser-'));
const chrome = spawn(process.env.EJUDGE_TEST_CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', [
    '--headless', '--disable-gpu', '--no-first-run', '--no-default-browser-check',
    `--user-data-dir=${profile}`, '--remote-debugging-port=0', 'about:blank'
], { stdio: 'ignore' });
let socket;
let next_id = 0;
const pending = new Map();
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
        if (message.method === 'Runtime.exceptionThrown') exceptions.push(message.params.exceptionDetails.text);
    });
    await command('Page.enable');
    await command('Runtime.enable');
    await mkdir(destination, { recursive: true });
    await command('Page.navigate', { url: base + '/new-client?contest_id=1&locale_id=0' });
    await wait_page('document.querySelector("input[name=password]")');
    await evaluate(`(() => {
        const input = document.querySelector('input[name=password]');
        input.value = ${JSON.stringify(process.env.EJUDGE_TEST_PASSWORD)};
        input.form.elements.login.value = ${JSON.stringify(process.env.EJUDGE_TEST_LOGIN)};
        input.form.querySelector('input[type=submit],button[type=submit]').click();
    })()`);
    await wait_page('location.search.includes("SID=")');
    const sid = new URL(await evaluate('location.href')).searchParams.get('SID');
    const header = await readFile('ejudge/include/ejudge/new_server_proto.h', 'utf8');
    const action = header.match(/NEW_SRV_ACTION_[A-Z0-9_]+/g).indexOf('NEW_SRV_ACTION_VIEW_SOURCE') + 1;
    const url = new URL(base + '/new-client');
    url.search = new URLSearchParams({ SID: sid, action, run_id: first_run });
    await command('Page.navigate', { url: url.href });
    await wait_page('document.querySelector("#ej-source-compare button:not([disabled])")');
    const own_ids = await evaluate('[...document.querySelectorAll("#ej-compare-own-runs option")].map(option => option.value)');
    assert(own_ids.includes(first_run) && own_ids.includes(second_run));
    assert(!own_ids.includes(other_run), 'Another participant appears in the source comparison choices');
    assert.equal(await evaluate('document.querySelector("#ej-source-compare").dataset.contestId'), '1');
    assert(await evaluate('!!document.querySelector("#ej-run-source code .token")'), 'Original Prism source is missing');
    await evaluate(`(() => {
        const form = document.getElementById('ej-source-compare');
        form.elements.first_run.value = ${JSON.stringify(first_run)};
        form.elements.second_run.value = ${JSON.stringify(second_run)};
        form.querySelector('button').click();
    })()`);
    await wait_page('document.getElementById("ej-compare-dialog").open || document.getElementById("ej-compare-message").textContent.startsWith("Cannot")');
    assert(await evaluate('document.getElementById("ej-compare-dialog").open'), await evaluate('document.getElementById("ej-compare-message").textContent'));
    assert(await evaluate('!!document.querySelector(".ej-compare-changed")'), 'Changed line not marked');
    assert(await evaluate('!!document.querySelector(".ej-compare-table .token.keyword")'), 'Compared source has no syntax highlighting');
    const headings = await evaluate('[...document.querySelectorAll(".ej-compare-table th")].map(cell => cell.textContent)');
    assert(headings[0].includes('#' + first_run) && headings[1].includes('#' + second_run));
    assert(headings[1].includes('OK'));
    for (const width of [1440, 1024, 768, 390, 320]) {
        await screenshot('source-comparison', width);
        assert(await evaluate(`(() => {
            const box = document.getElementById('ej-compare-dialog').getBoundingClientRect();
            return box.left >= 0 && box.right <= innerWidth && box.top >= 0 && box.bottom <= innerHeight;
        })()`), 'Comparison dialog does not fit at width ' + width);
    }
    await evaluate(`(() => {
        document.getElementById('ej-compare-dialog').close();
        const form = document.getElementById('ej-source-compare');
        form.elements.second_run.value = ${JSON.stringify(other_run)};
        form.querySelector('button').click();
    })()`);
    await wait_page('document.getElementById("ej-compare-message").textContent.startsWith("Cannot")');
    assert.equal(await evaluate('document.getElementById("ej-compare-dialog").open'), false);
    assert.equal(await evaluate('document.getElementById("ej-compare-result").children.length'), 0);
    assert(await evaluate('!!document.querySelector("#ej-run-source code")'), 'Original source disappeared after failed comparison');
    assert.deepEqual(exceptions, []);
    console.log('PASS: own-source diff, verdicts, real Prism highlighting, 5 viewport sizes and ordinary denial for another participant source');
} finally {
    socket?.close();
    chrome.kill('SIGTERM');
    await Promise.race([new Promise(resolve => chrome.once('exit', resolve)), setTimeout(3000)]);
    await rm(profile, { recursive: true, force: true });
}
