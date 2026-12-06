import assert from 'node:assert/strict';
import { createHmac } from 'node:crypto';
import { spawn } from 'node:child_process';
import { mkdtemp, readFile, rm, mkdir, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { setTimeout } from 'node:timers/promises';

const base = process.argv[2];
assert(new URL(base).hostname === '127.0.0.1');
const profile = await mkdtemp(join(tmpdir(), 'ejudge-totp-browser-'));
const chrome = spawn(process.env.EJUDGE_TEST_CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', [
    '--headless', '--disable-gpu', '--no-first-run', '--no-default-browser-check',
    `--user-data-dir=${profile}`, '--remote-debugging-port=0', 'about:blank'
], { stdio: 'ignore' });
let socket;
let next_id = 0;
const pending = new Map();
const origins = [];
let contest_logo;

function code(secret, offset = 0) {
    const alphabet = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567';
    let bits = 0, count = 0;
    const bytes = [];
    for (const c of secret) {
        bits = (bits << 5) | alphabet.indexOf(c);
        count += 5;
        if (count >= 8) { count -= 8; bytes.push((bits >> count) & 255); }
    }
    const counter = Buffer.alloc(8);
    counter.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30000) + offset));
    const value = createHmac('sha1', Buffer.from(bytes)).update(counter).digest();
    return String((value.readUInt32BE(value[19] & 15) & 0x7fffffff) % 1000000).padStart(6, '0');
}

async function command(method, params = {}) {
    const id = ++next_id;
    let timer;
    const response = await new Promise((resolve, reject) => {
        timer = globalThis.setTimeout(() => reject(new Error('Browser command timed out: ' + method)), 15000);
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
    for (let i = 0; i < 75; ++i) {
        try {
            if (await evaluate(`document.readyState === 'complete' && (${expression})`)) return;
        } catch { /* Navigation can replace the execution context. */ }
        await setTimeout(100);
    }
    throw new Error('Browser page did not reach expected state: ' + await evaluate('document.title')
        + '; form Origin: ' + origins.at(-1));
}

async function login(name) {
    await command('Network.clearBrowserCookies');
    await command('Page.navigate', { url: base + '/new-client?contest_id=1&locale_id=0' });
    await wait_page('document.querySelector("input[name=password]")');
    contest_logo = await evaluate('document.querySelector("#l11 img").src');
    await evaluate(`(() => {
        const input = document.querySelector('input[name=password]');
        input.value = 'browser-password';
        input.form.elements.login.value = ${JSON.stringify(name)};
        input.form.querySelector('input[type=submit],button[type=submit]').click();
    })()`);
}

async function confirm(secret, offset = 0) {
    await evaluate(`(() => {
        const input = document.querySelector('input[name=totp_code]');
        input.value = ${JSON.stringify(code(secret, offset))};
        input.form.querySelector('input[type=submit],button[type=submit]').click();
    })()`);
}

async function check_setup() {
    await wait_page('document.querySelector("input[name=totp_code]") && document.querySelector("code")');
    assert(await evaluate('[...document.styleSheets].some(s => s.href?.endsWith("unpriv3.css"))'));
    assert(await evaluate('document.querySelector("img.totp-qr").complete && document.querySelector("img.totp-qr").naturalWidth > 0'));
    assert(!await evaluate('document.body.innerText.includes("Connecting the authenticator revokes")'));
    assert(!await evaluate('document.querySelector("svg")'));
    assert.equal(await evaluate('document.querySelector(".totp-logo img").src'), contest_logo);
    assert(await evaluate('!document.querySelector(".totp-logo").closest("a") && !document.querySelector(".totp-logo a")'));
    assert(await evaluate('document.querySelector(".totp-logo img").complete && document.querySelector(".totp-logo img").naturalWidth > 0'));
    assert(await evaluate(`(() => {
        const link = document.querySelector('.totp-nav a.menu');
        const url = new URL(link.href);
        return link.textContent === 'Main' && url.searchParams.get('contest_id') === '1'
            && !url.searchParams.has('SID') && !url.searchParams.has('totp_challenge');
    })()`));
    assert(await evaluate('document.body.innerText.includes("Modified by Artem Mirijanyan.")'));
    for (const width of [1440, 768, 390, 320]) {
        await command('Emulation.setDeviceMetricsOverride', { width, height: 900, deviceScaleFactor: 1, mobile: false });
        await evaluate('document.fonts.ready.then(() => true)');
        assert(await evaluate('document.documentElement.scrollWidth <= innerWidth'), 'Horizontal overflow at ' + width);
        assert(await evaluate(`(() => {
            const logo = document.querySelector('.totp-logo');
            const nav = document.querySelector('.totp-nav');
            const title = document.querySelector('#l12 .main_phrase');
            const image = logo.getBoundingClientRect();
            const panel = nav.getBoundingClientRect();
            return !nav.contains(logo) && image.right <= panel.left
                && title.getBoundingClientRect().bottom <= panel.top;
        })()`), 'Logo must stay outside and left of the navigation at ' + width);
    }
    return evaluate('document.querySelector("code").textContent.trim()');
}

try {
    let port;
    for (let i = 0; i < 100; ++i) {
        try { [port] = (await readFile(join(profile, 'DevToolsActivePort'), 'utf8')).split('\n'); break; }
        catch { await setTimeout(100); }
    }
    assert(port, 'Chrome did not start');
    const pages = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
    socket = new WebSocket(pages.find(p => p.type === 'page').webSocketDebuggerUrl);
    await new Promise((resolve, reject) => {
        socket.addEventListener('open', resolve, { once: true });
        socket.addEventListener('error', reject, { once: true });
    });
    socket.addEventListener('message', ({ data }) => {
        const message = JSON.parse(data);
        if (message.method === 'Network.requestWillBeSent') {
            const request = message.params.request;
            if (request.method === 'POST' && request.postData?.includes('totp_challenge=')) {
                origins.push(request.headers.Origin || request.headers.origin || '(absent)');
            }
        }
        pending.get(message.id)?.(message);
    });
    await command('Page.enable');
    await command('Network.enable');
    await login('web-browser');
    await check_setup();
    await evaluate('document.querySelector(".totp-nav a.menu").click()');
    await wait_page('document.querySelector("input[name=password]")');
    assert(!await evaluate('location.search.includes("SID=")'));
    await login('web-browser');
    const mandatory_secret = await check_setup();
    await confirm(mandatory_secret);
    await wait_page('location.search.includes("SID=") && !document.querySelector("input[name=totp_code]")');
    assert.equal(origins.at(-1), base, 'Browser must retain the true Origin');
    await login('web-browser');
    await wait_page('document.querySelector("input[name=totp_code]")');
    assert(!await evaluate('document.querySelector("code")'));
    if (process.env.EJUDGE_TEST_SCREENSHOTS) {
        await mkdir(process.env.EJUDGE_TEST_SCREENSHOTS, { recursive: true });
        for (const width of [1440, 390]) {
            await command('Emulation.setDeviceMetricsOverride', { width, height: 900, deviceScaleFactor: 1, mobile: false });
            const { data } = await command('Page.captureScreenshot', { format: 'png' });
            await writeFile(join(process.env.EJUDGE_TEST_SCREENSHOTS, `totp-header-${width}.png`), Buffer.from(data, 'base64'));
        }
    }
    await confirm(mandatory_secret, 1);
    await wait_page('location.search.includes("SID=") && !document.querySelector("input[name=totp_code]")');
    console.log('PASS: Chrome mandatory enrollment and later MFA login; true Origin, rendered QR and responsive original styles');

    await login('web-browser-optional');
    await wait_page('location.search.includes("SID=")');
    const sid = await evaluate('new URLSearchParams(location.search).get("SID")');
    await command('Page.navigate', { url: base + '/new-client?SID=' + sid + '&action=143&locale_id=0' });
    await wait_page('document.querySelector("input[name=totp_password]")');
    await evaluate(`(() => {
        const input = document.querySelector('input[name=totp_password]');
        input.value = 'browser-password';
        input.form.querySelector('input[type=submit],button[type=submit]').click();
    })()`);
    const optional_secret = await check_setup();
    await confirm(optional_secret);
    await wait_page('location.search.includes("SID=") && !document.querySelector("input[name=totp_code]")');
    const new_sid = await evaluate('new URLSearchParams(location.search).get("SID")');
    await command('Page.navigate', { url: base + '/new-client?SID=' + new_sid + '&action=143&locale_id=0' });
    await wait_page('document.body.innerText.includes("Authenticator connected.")');
    assert(!await evaluate('document.querySelector("input[name=totp_password]")'));
    console.log('PASS: Chrome voluntary enrollment remains connected after redirect; no code or secret logged');
} finally {
    socket?.close();
    chrome.kill('SIGTERM');
    await Promise.race([new Promise(resolve => chrome.once('exit', resolve)), setTimeout(3000)]);
    await rm(profile, { recursive: true, force: true });
}
