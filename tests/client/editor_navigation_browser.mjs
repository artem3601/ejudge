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
const contest_id = process.env.EJUDGE_TEST_CONTEST || '1';
assert(['1', '4'].includes(contest_id));
assert(['localhost', '127.0.0.1'].includes(new URL(base).hostname));
const profile = await mkdtemp(join(tmpdir(), 'ejudge-editor-browser-'));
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
    await command('Page.navigate', { url: base + '/new-client?contest_id=' + contest_id + '&locale_id=0' });
    await wait_page('document.querySelector("input[name=password]")');
    await evaluate(`(() => {
        const input = document.querySelector('input[name=password]');
        input.value = ${JSON.stringify(process.env.EJUDGE_TEST_PASSWORD)};
        input.form.elements.login.value = ${JSON.stringify(process.env.EJUDGE_TEST_LOGIN)};
        input.form.querySelector('input[type=submit],button[type=submit]').click();
    })()`);


    await wait_page('location.search.includes("SID=")');
    const header = await readFile('ejudge/include/ejudge/new_server_proto.h', 'utf8');
    const action = header.match(/NEW_SRV_ACTION_[A-Z0-9_]+/g).indexOf('NEW_SRV_ACTION_VIEW_PROBLEM_SUBMIT') + 1;
    const url = new URL(await evaluate('location.href'));
    url.searchParams.set('action', action); url.searchParams.set('prob_id', '1');
    await command('Page.navigate', {url:url.href});
    await wait_page('document.querySelector("textarea[data-ejudge-editor]")');
    for (const file of ['code_editor.js', 'unpriv3.css']) {
        const version = createHash('sha256').update(await readFile('ejudge/style/' + file)).digest('hex').slice(0, 12);
        assert(await evaluate(`!!document.querySelector('[src$="${file}?v=${version}"],[href$="${file}?v=${version}"]')`), 'Stale asset: ' + file);
    }
    assert.equal(await evaluate('document.querySelectorAll("#probNavTopList").length'), 1);
    assert.equal(await evaluate('document.querySelectorAll("#probNavBottomList").length'), 0);
    assert(await evaluate(`(() => {
        const nav = document.getElementById('probNavTopList').getBoundingClientRect();
        const status = document.getElementById('currentTime').getBoundingClientRect();
        const content = document.getElementById('probNavTaskArea').getBoundingClientRect();
        return nav.top >= status.bottom && nav.bottom <= content.top;
    })()`), 'Problem navigation overlaps status or content');
    assert(await evaluate(`(() => {
        const links=[...document.querySelectorAll('#probNavTopList li > div')];
        const centers=links.map(e=>{ const r=e.getBoundingClientRect();return r.bottom; });
        return centers.length >= 1 && Math.max(...centers)-Math.min(...centers) <= 1;
    })()`), 'Problem backgrounds do not share the bottom edge');
    const languages = await evaluate(`[...document.querySelector('textarea[name=text_form]').form.elements.lang_id.options].map(o => ({value:o.value, name:o.text}))`);
    for (const language of languages.filter(x => x.value)) {
        const grammar = await evaluate(`codeEditorLanguage(${JSON.stringify(language.name)})`);
        if (!grammar) continue;
        await evaluate(`(() => {
            const area=document.querySelector('textarea[name=text_form]'), select=area.form.elements.lang_id;
            select.value=${JSON.stringify(language.value)}; select.dispatchEvent(new Event('change'));
        })()`);
        const sample = grammar == 'python' ? 'def solve():\n    print("Hello", 42)' : grammar == 'perl' ? 'my $value = 42; print "Hello";' : 'int main() { return 42; }';
        await evaluate(`(() => {
            const area=document.querySelector('textarea[name=text_form]');
            area.value=${JSON.stringify(sample)};area.dispatchEvent(new Event('input'));
        })()`);
        await setTimeout(100);
        assert(await evaluate(`!!document.querySelector('textarea[name=text_form]').closest('.ej-code-highlight')?.querySelector('.token')`), 'No highlighting for ' + language.name);
    }
    // Native selects may report their live value before the final change event.
    await evaluate(`(() => {
        const area=document.querySelector('textarea[name=text_form]'), select=area.form.elements.lang_id;
        select.value=[...select.options].find(o=>o.text.startsWith('g++ -')).value;
        select.dispatchEvent(new Event('change'));
    })()`);
    await setTimeout(100);
    await evaluate(`(() => {
        const area=document.querySelector('textarea[name=text_form]'), select=area.form.elements.lang_id;
        area.value=${JSON.stringify('def solve():\n    return 42')};area.dispatchEvent(new Event('input'));
    })()`);
    await setTimeout(100);
    await evaluate(`(() => {
        const area=document.querySelector('textarea[name=text_form]'), select=area.form.elements.lang_id;
        select.value=[...select.options].find(o=>o.text.startsWith('python3 -')).value;
        select.dispatchEvent(new Event('input'));
    })()`);
    await setTimeout(100);
    assert.equal(await evaluate(`document.querySelector('textarea[name=text_form]').closest('.ej-code-editor').querySelector('.token.keyword').textContent`), 'def');
    for (const width of [1440,768,390,320]) await screenshot('editor-navigation',width);
    await command('Emulation.setDeviceMetricsOverride', {width:1440,height:1000,deviceScaleFactor:1,mobile:false});
    await evaluate(`document.querySelector('textarea[name=text_form]').scrollIntoView({block:'center'})`);
    await screenshot('python-editor',1440);
    await command('Page.reload');
    await wait_page('document.querySelector("textarea[data-ejudge-editor]")');
    assert.equal(await evaluate('document.querySelectorAll("#probNavBottomList").length'), 0);
    assert.deepEqual(exceptions, []);
    console.log('PASS: one top navigation below status; real C/C++/Perl/Python selectors, live select input event, reload with cache and 4 viewport captures');
} finally {
    socket?.close(); chrome.kill('SIGTERM');
    await Promise.race([new Promise(resolve=>chrome.once('exit',resolve)),setTimeout(3000)]);
    await rm(profile,{recursive:true,force:true,maxRetries:10,retryDelay:200});
}
