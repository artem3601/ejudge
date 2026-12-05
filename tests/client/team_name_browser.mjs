/* Copyright (C) 2026 Ejudge fork contributors. */
/* Modified by Artem Mirijanyan. */
/* Distributed under the GNU GPL, version 2 or any later version. */

import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { spawn } from 'node:child_process';
import { mkdtemp, readFile, rm, mkdir, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { setTimeout } from 'node:timers/promises';

const [base, destination] = process.argv.slice(2);
assert(process.env.EJUDGE_TEST_LOGIN && process.env.EJUDGE_TEST_PASSWORD);
assert(['localhost', '127.0.0.1'].includes(new URL(base).hostname));
const profile = await mkdtemp(join(tmpdir(), 'ejudge-team-browser-'));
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
    await command('Page.navigate', { url: base + '/new-client?contest_id=6&locale_id=0' });
    await wait_page('document.querySelector("input[name=password]")');
    await evaluate(`(() => {
        const input = document.querySelector('input[name=password]');
        input.value = ${JSON.stringify(process.env.EJUDGE_TEST_PASSWORD)};
        input.form.elements.login.value = ${JSON.stringify(process.env.EJUDGE_TEST_LOGIN)};
        input.form.querySelector('input[type=submit],button[type=submit]').click();
    })()`);

    await wait_page('document.getElementById("ej-team-name-form")');
    const version = createHash('sha256').update(await readFile('ejudge/style/unpriv3.css')).digest('hex').slice(0, 12);
    assert(await evaluate(`!!document.querySelector('link[href$="unpriv3.css?v=${version}"]')`), 'Stale stylesheet version');
    await command('Page.reload');
    await wait_page('document.getElementById("ej-team-name-form")');
    assert(await evaluate(`!!document.querySelector('link[href$="unpriv3.css?v=${version}"]')`), 'Cached page uses stale stylesheet');
    const requests = [];
    socket.addEventListener('message', ({ data }) => {
        const message = JSON.parse(data);
        if (message.method === 'Network.requestWillBeSent') requests.push(message.params.request.url);
    });
    await command('Network.enable');
    for (const width of [1440, 768, 390, 320]) {
        assert(await screenshot('team-name', width), 'Page exceeds viewport at ' + width);
        assert(await evaluate(`(() => {
            const elements = document.querySelectorAll('#ej-team-name-form input:not([type=hidden])');
            return [...elements].every(element => {
                const rect = element.getBoundingClientRect();
                return rect.left >= 0 && rect.right <= innerWidth && rect.width > 0;
            });
        })()`), 'Form control exceeds viewport at ' + width);
    }
    await setTimeout(2500);
    assert(!requests.some(url => /json-user-state|action=\d+/.test(url)), 'Unexpected polling before registration');
    assert.deepEqual(exceptions, []);
    console.log('PASS: first-login team form at 1440/768/390/320 px, controls inside viewport, no JavaScript exceptions or polling');
} finally {
    socket?.close();
    chrome.kill('SIGTERM');
    await Promise.race([new Promise(resolve => chrome.once('exit', resolve)), setTimeout(3000)]);
    await rm(profile, { recursive: true, force: true });
}
