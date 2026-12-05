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
const profile = await mkdtemp(join(tmpdir(), 'ejudge-navigation-browser-'));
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

    await evaluate('document.fonts.ready.then(() => true)');
    if (process.env.EJUDGE_TEST_UPSTREAM_CSS) {
        const upstream=await readFile(process.env.EJUDGE_TEST_UPSTREAM_CSS,'utf8');
        const original=await evaluate(`(() => {
            window.upstreamLinks=[...document.querySelectorAll('link[href*="unpriv3.css"]')];
            upstreamLinks.forEach(e=>e.disabled=true);
            window.upstreamStyle=document.createElement('style');upstreamStyle.textContent=${JSON.stringify(upstream)};document.head.appendChild(upstreamStyle);
            return [...document.querySelectorAll('#probNavTopList li > div')].map(e=>{ const r=e.getBoundingClientRect();return [r.width,r.height]; });
        })()`);
        const restored=await evaluate(`(() => {
            upstreamStyle.remove();upstreamLinks.forEach(e=>e.disabled=false);
            return [...document.querySelectorAll('#probNavTopList li > div')].map(e=>{ const r=e.getBoundingClientRect();return [r.width,r.height]; });
        })()`);
        assert.deepEqual(restored,original,'Background dimensions differ from pinned upstream CSS');
        console.log('PASS: active and ordinary background widths/heights exactly match original upstream CSS');
    }
    const measurements = [];
    for (const width of [320,390,768,1024,1440,1920]) {
        await command('Emulation.setDeviceMetricsOverride', {width,height:1000,deviceScaleFactor:1,mobile:false});
        for (const count of [1,2,7,30,100]) {
            for (const status of ['on','alarm','off','error']) {
                const result = await evaluate(`(() => {
                    const ul = document.querySelector('#probNavTopList ul');
                    const template = ul.firstElementChild.cloneNode(true);
                    ul.replaceChildren();
                    for (let i=0;i<${count};++i) {
                        const li=template.cloneNode(true),a=li.querySelector('a'),box=li.querySelector('div');
                        li.removeAttribute('id');li.className='';
                        if(i==${count}-1)li.id='nTopNavSelected';
                        box.className=i==${count}-1?'nProbCurrent':['nProbEmpty','nProbOk','nProbBad','nProbTrans','nProbDisabled'][i%5];
                        a.textContent=${count}>=30?'Task '+(i+1):String(i+1);
                        ul.appendChild(li);
                    }
                    const line=document.getElementById('statusLine');
                    line.className='server_status_${status} with-problem-navigation';
                    const nav=document.getElementById('probNavTopList').getBoundingClientRect();
                    const boundary=ul.getBoundingClientRect(),s=line.getBoundingClientRect();
                    const title=document.querySelector('#probNavTaskArea h2').getBoundingClientRect();
                    const cells=[...ul.querySelectorAll('li > div')].map(e=>e.getBoundingClientRect());
                    const overlap=cells.some((a,i)=>cells.slice(i+1).some(b=>Math.min(a.right,b.right)-Math.max(a.left,b.left)>1 && Math.min(a.bottom,b.bottom)-Math.max(a.top,b.top)>1));
                    return {gap:Math.min(...cells.map(r=>r.top))-s.bottom,titleGap:title.top-nav.bottom,
                        rows:new Set(cells.map(r=>Math.round(r.top))).size,
                        contained:cells.every(r=>r.left>=boundary.left-.5 && r.right<=Math.min(boundary.right,innerWidth)+.5 && r.top>=s.bottom-.5 && r.bottom<=nav.bottom+.5),
                        overlap, width:innerWidth,count:${count},status:'${status}'};
                })()`);
                assert(result.gap>=1 && result.gap<=6, 'Wrong space between status and tabs: '+JSON.stringify(result));
                assert(result.contained && !result.overlap, 'Overlapping or clipped tabs: '+JSON.stringify(result));
                assert(result.titleGap>=0 && result.titleGap<=32, 'Wrong content spacing: '+JSON.stringify(result));
                if(count==100)assert(result.rows>1, 'Tabs failed to wrap');
                measurements.push(result);
                if(status=='on' && [1,30].includes(count) && [320,768,1440].includes(width)) {
                    await screenshot('tasks-'+count,width);
                }
            }
        }
    }
    await command('Page.reload');
    await wait_page('document.querySelector("#probNavTopList")');
    assert.equal(await evaluate('document.querySelectorAll("#probNavTopList a.tab").length'),2);
    await evaluate(`document.querySelector('#probNavTopList li:last-child a').click()`);
    await wait_page(`new URL(location.href).searchParams.get('prob_id') === '2' && document.querySelector('#nTopNavSelected a')?.textContent === 'B'`);
    assert.equal(await evaluate('document.querySelectorAll("#probNavTopList").length'),1);
    assert.deepEqual(exceptions,[]);
    console.log('PASS: '+measurements.length+' layouts, 1/2/7/30/100 tabs, 320–1920 px, 4 status styles; upstream-sized backgrounds have a small status gap, wrap without overlaps, content follows; fixture unchanged');
} finally {
    socket?.close();chrome.kill('SIGTERM');
    await Promise.race([new Promise(resolve=>chrome.once('exit',resolve)),setTimeout(3000)]);
    await rm(profile,{recursive:true,force:true,maxRetries:10,retryDelay:200});
}
