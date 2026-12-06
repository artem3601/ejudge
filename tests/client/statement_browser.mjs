/* Copyright (C) 2026 Ejudge fork contributors. */
/* Modified by Artem Mirijanyan. */
/* Distributed under the GNU GPL, version 2 or any later version. */

import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { mkdtemp, readFile, rm, mkdir, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { setTimeout } from 'node:timers/promises';

const [base, destination] = process.argv.slice(2);
assert.equal(base, 'http://localhost:18091');
assert(process.env.EJUDGE_STATEMENT_PASSWORD);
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

async function click_sample(selector, framed = true) {
    const point = await evaluate(`(() => {
        const frame = ${framed} ? document.querySelector('#polygon_iframe iframe') : null;
        const doc = frame ? frame.contentDocument : document;
        const button = doc.querySelector(${JSON.stringify(selector)});
        button.scrollIntoView({block:'center'});
        const bounds = button.getBoundingClientRect();
        const parent = frame ? frame.getBoundingClientRect() : {left:0,top:0};
        return {x:parent.left + bounds.left + bounds.width/2, y:parent.top + bounds.top + bounds.height/2};
    })()`);
    await command('Input.dispatchMouseEvent', {type:'mousePressed',button:'left',clickCount:1,...point});
    await command('Input.dispatchMouseEvent', {type:'mouseReleased',button:'left',clickCount:1,...point});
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
    await command('Browser.grantPermissions', {origin: base, permissions: ['clipboardReadWrite', 'clipboardSanitizedWrite']});
    await command('Page.navigate', {url: base + '/new-client?contest_id=3&locale_id=1'});
    await wait_page('document.querySelector("input[name=password]")');
    assert.equal(await evaluate('getComputedStyle(document.getElementById("container")).backgroundColor'), 'rgb(253, 253, 253)');
    await screenshot('login-background', 3000);
    await command('Emulation.setDeviceMetricsOverride', {width:1440,height:1000,deviceScaleFactor:1,mobile:false});
    await evaluate(`(() => {
        const form = document.querySelector('input[name=password]').form;
        form.elements.login.value = 'jplag_one';
        form.elements.password.value = ${JSON.stringify(process.env.EJUDGE_STATEMENT_PASSWORD)};
        form.querySelector('input[type=submit],button[type=submit]').click();
    })()`);
    await wait_page('location.search.includes("SID=")');
    assert(await evaluate(`['A','B'].every(name => [...document.querySelectorAll('a.tab')].some(a => a.textContent.trim() === name))`), 'Top problem navigation must match contest 1');
    const problem_url = await evaluate(`(() => {
        const links = [...document.querySelectorAll('a[href]')];
        const task = links.find(a => a.textContent.trim() === 'A');
        if (task) return task.href;
        const a = links.find(a => a.textContent.trim() === 'Отправить');
        if (!a) return null;
        const url = new URL(a.href); url.searchParams.set('prob_id', '1'); return url.href;
    })()`);
    assert(problem_url, 'Task A link absent: ' + await evaluate('document.body.innerText.slice(0, 900)'));
    const settings_url = await evaluate(`[...document.querySelectorAll('a[href]')].find(a => ['Настройки','Settings'].includes(a.textContent.trim()))?.href`);
    assert(settings_url);
    async function choose_language(locale) {
        await command('Page.navigate', {url:settings_url});
        await wait_page('document.querySelector("select[name=locale_id]")');
        await evaluate(`(() => {
            const select = document.querySelector('select[name=locale_id]');
            select.value = ${JSON.stringify(String(locale))};
            window.ej_statement_changing_language = true;
            select.form.querySelector('input[type=submit],button[type=submit]').click();
        })()`);
        await wait_page('!window.ej_statement_changing_language && !document.querySelector("input[name=password]")');
    }
    async function imported_language(title, language) {
        await command('Page.navigate', {url:problem_url});
        await wait_page(`document.querySelector('#polygon_iframe iframe')?.contentDocument?.querySelector('h2')?.textContent === ${JSON.stringify(title)}`);
        await wait_page(`(() => {
            const doc = document.querySelector('#polygon_iframe iframe').contentDocument;
            return doc.defaultView.getComputedStyle(doc.body).getPropertyValue('--ej-statement-language').trim() === ${JSON.stringify(language)};
        })()`);
    }
    await command('Page.navigate', {url: problem_url});
    await wait_page('document.readyState === "complete"');
    const state = await evaluate(`({root: !!document.querySelector('.ej-problem-statement'),
        frame: !!document.querySelector('#polygon_iframe iframe'),
        script: !!document.querySelector('script[src$="statement.js"]'),
        content: document.querySelector('#polygon_iframe iframe')?.contentDocument?.body?.innerText.slice(0,200),
        body: document.body.innerText.slice(0,1200)})`);
    assert(state.root && state.frame && state.script, JSON.stringify(state));
    assert.equal(await evaluate('document.querySelector("#polygon_iframe iframe").contentDocument.querySelector("h2").textContent'), 'Суммы массивов');
    await wait_page('document.querySelector("#polygon_iframe iframe")?.contentDocument?.querySelector(".ej-sample-tools button")');
    await wait_page('document.querySelector("#polygon_iframe iframe").contentDocument.querySelector("mjx-container")');
    await wait_page('document.querySelector("#polygon_iframe iframe").contentDocument.fonts.status === "loaded"');
    assert(await evaluate(`(() => {
        const fonts = [...document.querySelector('#polygon_iframe iframe').contentDocument.fonts];
        return ['PT Sans','Source Code Pro'].every(name => fonts.some(font => font.family.includes(name) && font.status === 'loaded'));
    })()`), 'Imported statement must load the actual native fonts');
    const imported_typography = await evaluate(`(() => {
        const doc = document.querySelector('#polygon_iframe iframe').contentDocument;
        function style(selector) {
            const s = doc.defaultView.getComputedStyle(doc.querySelector(selector));
            return ['fontFamily','fontSize','fontWeight','lineHeight','marginTop','marginBottom','paddingTop','paddingLeft'].map(name=>s[name]);
        }
        const wrapper = doc.querySelector('.problem-statement');
        if (doc.defaultView.getComputedStyle(wrapper).paddingLeft !== '0px') throw new Error('Imported wrapper retains foreign spacing');
        return {paragraph:style('#statement-description'), title:style('.problem-statement>h2'), sample:style('.input pre')};
    })()`);
    await evaluate('document.querySelector("#polygon_iframe iframe").scrollIntoView({block:"start"})');
    await screenshot('statement-typography', 1440);
    const initial_height = await evaluate('document.querySelector("#polygon_iframe iframe").getBoundingClientRect().height');
    assert(initial_height > 700, 'Long statement remains clipped to the old frame height');
    const geometry = await evaluate(`(() => {
        const frame = document.querySelector('#polygon_iframe iframe');
        return [frame.getBoundingClientRect().width, frame.parentElement.getBoundingClientRect().width,
                frame.contentDocument.body.scrollHeight, frame.clientHeight];
    })()`);
    assert(Math.abs(geometry[0] - geometry[1]) < 2);
    assert(geometry[2] <= geometry[3]);
    await evaluate(`(() => {
        const doc = document.querySelector('#polygon_iframe iframe').contentDocument;
        const node = doc.querySelector('.input [data-ej-case="2"]');
        node.dispatchEvent(new MouseEvent('mouseenter'));
        const active = doc.querySelectorAll('.ej-sample-case-active');
        if (active.length !== 2 || !doc.querySelector('.output [data-ej-case="2"]').classList.contains('ej-sample-case-active')) throw new Error('Wrong case/output association');
        if ([...active].some(element => doc.defaultView.getComputedStyle(element).backgroundColor !== 'rgb(255, 253, 227)' || doc.defaultView.getComputedStyle(element).outlineStyle !== 'none')) throw new Error('Hover must use a pale yellow background without outlines');
        node.dispatchEvent(new MouseEvent('mouseleave'));
        if (doc.querySelector('.ej-sample-case-active')) throw new Error('Hover state not cleared');
    })()`);
    await click_sample('.input button');
    await wait_page('document.querySelector("#polygon_iframe iframe").contentDocument.querySelector(".input button").textContent === "Скопировано"');
    assert.equal(await evaluate('navigator.clipboard.readText()'), '3\n3\n1 2 3\n2\n10 20\n4\n-1 0 1 5\n');
    await click_sample('.output button');
    await wait_page('document.querySelector("#polygon_iframe iframe").contentDocument.querySelector(".output button").textContent === "Скопировано"');
    assert.equal(await evaluate('navigator.clipboard.readText()'), '6\n30\n5\n');
    await evaluate(`(() => {
        const doc = document.querySelector('#polygon_iframe iframe').contentDocument;
        function copy_allowed(selector) {
            const element = doc.querySelector(selector);
            const range = doc.createRange(); range.selectNodeContents(element);
            doc.getSelection().removeAllRanges(); doc.getSelection().addRange(range);
            const event = new Event('copy', {bubbles:true,cancelable:true});
            doc.body.dispatchEvent(event); return !event.defaultPrevented;
        }
        if (copy_allowed('#statement-description') || !copy_allowed('.input pre')) throw new Error('Copy scope incorrect');
        doc.getSelection().removeAllRanges();
    })()`);
    for (const width of [1440, 768, 390, 320]) {
        await screenshot('statement-formulas', width);
        await setTimeout(100);
        assert(await evaluate(`(() => {
            const frame = document.querySelector('#polygon_iframe iframe');
            const outer = frame.getBoundingClientRect();
            const button = frame.contentDocument.querySelector('.input button').getBoundingClientRect();
            return outer.right <= innerWidth && outer.left + button.right <= innerWidth && frame.clientHeight >= frame.contentDocument.body.scrollHeight;
        })()`), 'Statement/copy button does not fit at ' + width);
    }
    await command('Emulation.setDeviceMetricsOverride', {width:1440,height:1000,deviceScaleFactor:1,mobile:false});
    await evaluate(`(() => {
        const doc = document.querySelector('#polygon_iframe iframe').contentDocument;
        doc.querySelector('.input [data-ej-case="2"]').dispatchEvent(new MouseEvent('mouseenter'));
    })()`);
    await screenshot('statement-hover', 1440);
    await evaluate(`(() => {
        const doc = document.querySelector('#polygon_iframe iframe').contentDocument;
        doc.getElementById('long-statement').remove();
    })()`);
    for (let i=0;i<60;++i) {
        if (await evaluate('document.querySelector("#polygon_iframe iframe").clientHeight') < initial_height - 400) break;
        await setTimeout(100);
    }
    assert(await evaluate('document.querySelector("#polygon_iframe iframe").clientHeight') < initial_height - 400, 'Frame did not shrink after layout change');
    const native_url = new URL(problem_url); native_url.searchParams.set('prob_id', '2');
    await command('Page.navigate', {url: native_url.href});
    await wait_page('document.querySelectorAll(".ej-sample-tools button").length === 4');
    assert.equal(await evaluate('document.querySelectorAll(".ej-sample-data").length'), 4);
    const native_typography = await evaluate(`(() => {
        function style(selector) {
            const s = getComputedStyle(document.querySelector(selector));
            return ['fontFamily','fontSize','fontWeight','lineHeight','marginTop','marginBottom','paddingTop','paddingLeft'].map(name=>s[name]);
        }
        return {paragraph:style('#native-description'),title:style('.ej-problem-statement h3'),sample:style('.ej-sample-data')};
    })()`);
    assert.deepEqual(imported_typography, native_typography, 'Imported statement typography must match native Ejudge');
    await command('Emulation.setDeviceMetricsOverride', {width:1440,height:1000,deviceScaleFactor:1,mobile:false});
    await click_sample('.ej-sample-tools button', false);
    await wait_page('document.querySelector(".ej-sample-tools button").textContent === "Скопировано"');
    assert.equal(await evaluate('navigator.clipboard.readText()'), '17 25\n');
    assert(await evaluate('!!document.querySelector("form input[name=prob_id]")'), 'Submission form lost');
    await screenshot('statement-native', 390);
    assert.equal(await evaluate('document.querySelector("#native-description").textContent'), 'Вычислите сумму двух чисел.');
    await choose_language(0);
    await imported_language('Sum of several arrays', 'en');
    await screenshot('statement-english', 1440);
    await command('Page.navigate', {url:native_url.href});
    await wait_page('document.querySelector("#native-description")?.textContent === "Compute the sum of two numbers."');
    await choose_language(2);
    await imported_language('Суммы массивов', 'ru');
    await command('Page.navigate', {url:native_url.href});
    await wait_page('document.querySelector("#native-description")?.textContent === "Compute the sum of two numbers."');
    await choose_language(1);
    await imported_language('Суммы массивов', 'ru');
    await screenshot('statement-russian', 1440);
    console.log('PASS: real Settings RU/EN switching for Polygon and native XML, distinct nested assets and missing Ukrainian translation fallback');
    console.log('PASS: real MathJax, full-width auto-growing/shrinking statement, exact input/output clipboard, linked case hover, scoped copying and native XML samples');
} finally {
    socket?.close();
    chrome.kill('SIGTERM');
    await Promise.race([new Promise(resolve => chrome.once('exit', resolve)), setTimeout(3000)]);
    await rm(profile, {recursive:true, force:true});
}
