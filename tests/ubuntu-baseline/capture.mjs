import assert from 'node:assert/strict';
import { randomBytes } from 'node:crypto';
import { readFile, mkdir, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { setTimeout } from 'node:timers/promises';

const [profile, destination, base_url] = process.argv.slice(2);
assert(process.env.EJUDGE_TEST_LOGIN && process.env.EJUDGE_TEST_PASSWORD);
const [port] = (await readFile(join(profile, 'DevToolsActivePort'), 'utf8')).split('\n');
const pages = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
const socket = new WebSocket(pages.find(page => page.type === 'page').webSocketDebuggerUrl);
await new Promise((resolve, reject) => {
    socket.addEventListener('open', resolve, { once: true });
    socket.addEventListener('error', reject, { once: true });
});
let next_id = 0;
const pending = new Map();
socket.addEventListener('message', ({ data }) => {
    const message = JSON.parse(data);
    pending.get(message.id)?.(message);
});
async function command(method, params = {}) {
    const id = ++next_id;
    const response = await new Promise((resolve) => {
        pending.set(id, resolve);
        socket.send(JSON.stringify({ id, method, params }));
    });
    pending.delete(id);
    if (response.error) throw new Error(`${method}: ${response.error.message}`);
    return response.result;
}
async function evaluate(expression) {
    const response = await command('Runtime.evaluate', {
        expression, awaitPromise: true, returnByValue: true
    });
    if (response.exceptionDetails) {
        throw new Error(response.exceptionDetails.exception?.description || response.exceptionDetails.text);
    }
    return response.result.value;
}
async function wait_page(expression) {
    for (let attempt = 0; attempt < 50; ++attempt) {
        try {
            if (await evaluate(`document.readyState === "complete" && (${expression})`)) return;
        } catch {
            // A redirect can replace the current execution context.
        }
        await setTimeout(200);
    }
    const info = await evaluate('({ title: document.title, path: location.pathname, text: document.body.innerText.slice(0, 180) })');
    throw new Error(JSON.stringify(info));
}
async function save(name, width = 1440, height = 960, mobile = false) {
    const sizes = process.env.EJUDGE_TEST_RESPONSIVE === '1' && name.endsWith('-desktop')
        ? [[1440, 960], [1024, 768], [768, 1024], [390, 844], [320, 740]]
        : [[width, height]];
    for (const [screen_width, screen_height] of sizes) {
        await save_view(name, screen_width, screen_height, mobile);
    }
}
async function save_view(name, width, height, mobile) {
    await command('Emulation.setDeviceMetricsOverride', {
        width, height, deviceScaleFactor: 1, mobile
    });
    if (mobile) await command('Emulation.setPageScaleFactor', {pageScaleFactor:1});
    await evaluate('document.fonts.ready.then(() => true)');
    if (name.startsWith('code-editor-')) await evaluate('document.querySelector("#ej-main-submit-tab textarea[name=text_form]").scrollIntoView({block:"center"})');
    await evaluate('new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))');
    assert(await evaluate('[...document.styleSheets].some(({href}) => href && href.includes("/ejudge/"))'));
    const { data } = await command('Page.captureScreenshot', { format: 'png' });
    const suffix = process.env.EJUDGE_TEST_RESPONSIVE === '1' ? `-${width}` : '';
    await writeFile(join(destination, `${name}${suffix}.png`), Buffer.from(data, 'base64'));
}
async function submit_login(route, login_name, login_password) {
    await command('Network.clearBrowserCookies');
    await command('Page.navigate', { url: `${base_url}${route}?contest_id=1&locale_id=0` });
    await wait_page('document.querySelector("input[name=password]")');
    await evaluate(`(() => {
        const password = document.querySelector('input[name=password]');
        const form = password.form;
        form.elements.login.value = ${JSON.stringify(login_name)};
        password.value = ${JSON.stringify(login_password)};
        if (form.elements.contest_id) form.elements.contest_id.value = '1';
        const submit = form.querySelector('input[type=submit], button[type=submit]');
        if (submit) submit.click(); else form.requestSubmit();
        return true;
    })()`);
}
async function login(route) {
    await submit_login(route, process.env.EJUDGE_TEST_LOGIN, process.env.EJUDGE_TEST_PASSWORD);
    await wait_page('!document.querySelector("input[name=password]") && /logout|log out|выход/i.test(document.body.innerText)');
}
async function check_controls(labels) {
    const content = await evaluate('document.body.innerText');
    for (const label of labels) assert(content.includes(label), `Missing control or label: ${label}`);
}
async function choose_locale(locale_id, title) {
    const expected_id = JSON.stringify(String(locale_id));
    await evaluate(`(() => {
        const select = document.querySelector('select[name=locale_id]');
        select.value = ${expected_id};
        if (select.value !== ${expected_id}) throw new Error('Locale is missing from the language selector');
        window.ejudge_test_switching_locale = true;
        select.form.querySelector('input[type=submit], button[type=submit]').click();
    })()`);
    await wait_page(`!window.ejudge_test_switching_locale && document.title === ${JSON.stringify(title)} && document.querySelector('select[name=locale_id]')?.value === ${expected_id}`);
}
async function click_link(label) {
    assert(await evaluate(`(() => {
        const link = [...document.querySelectorAll('a')].find(a => a.textContent.trim() === ${JSON.stringify(label)} && a.getClientRects().length);
        if (!link) return false;
        link.click();
        return true;
    })()`), `Missing link: ${label}`);
}
async function test_multipass_gui() {
    await evaluate(`(() => {
        const link = [...document.querySelectorAll('a')].find(a => a.textContent.trim() === 'Settings'
            && new URL(a.href).searchParams.get('contest_id') === '4');
        if (!link) throw new Error('Multi-pass fixture is absent');
        link.click();
    })()`);
    await wait_page('document.body.innerText.includes("View serve.cfg")');
    assert(!await evaluate('document.body.innerText.includes("Continue in this session")'), 'Existing editor session preserved');
    try {
        await click_link('Problems (serve.cfg)');
        await wait_page('[...document.querySelectorAll("a")].some(a => new URL(a.href).searchParams.get("prob_id") === "1")');
        await evaluate(`[...document.querySelectorAll('a')].find(a => new URL(a.href).searchParams.get('prob_id') === '1').click()`);
        await wait_page('typeof runningDialog !== "undefined" && !!document.getElementById("orig-run_count")');
        await evaluate('popupRunningDialog()');
        await wait_page('document.getElementById("edit-run_count").getClientRects().length > 0');
        assert.equal(await evaluate('document.getElementById("edit-run_count").value'), '11');
        await save('multipass-running-dialog');
        assert(!await evaluate('document.getElementById("RunningDialogDiv").innerText.includes("ICPC")'));
        await evaluate('void runningDialog.dialog("close")');
        await command('Emulation.setDeviceMetricsOverride', {width:390,height:844,deviceScaleFactor:1,mobile:true});
        await command('Emulation.setPageScaleFactor', {pageScaleFactor:1});
        await evaluate('popupRunningDialog()');
        assert(await evaluate('document.getElementById("RunningDialogDiv").closest(".ui-dialog").getBoundingClientRect().right <= 390'), JSON.stringify(await evaluate('({viewport:visualViewport.width,innerWidth,meta:document.querySelector("meta[name=viewport]")?.content,rect:document.getElementById("RunningDialogDiv").closest(".ui-dialog").getBoundingClientRect().toJSON()})')));
        await save_view('multipass-running-dialog-mobile',390,844,true);
        await evaluate('void runningDialog.dialog("close")');
        await command('Emulation.clearDeviceMetricsOverride');
        await evaluate('popupRunningDialog()');

        await evaluate(`(() => {
            document.getElementById('edit-run_count').value = '2';
            document.getElementById('edit-interactor_runs').value = '1 2';
            document.getElementById('edit-checker_protocol').value = 'polygon';
            document.getElementById('edit-checker_args').value = '"two words" third';
            document.getElementById('edit-interactor_args').value = '"another argument" fourth';
            document.querySelector('#RunningDialogDiv').closest('.ui-dialog').querySelectorAll('button').forEach(button => {
                if (button.textContent.trim() === 'Save') button.click();
            });
        })()`);
        await wait_page('document.getElementById("orig-run_count")?.value === "2"');
        assert.equal(await evaluate('document.getElementById("orig-interactor_runs").value'), '1 2');
        assert.equal(await evaluate('document.getElementById("orig-checker_protocol").value'), 'polygon');
        assert((await evaluate('document.getElementById("orig-checker_args").value')).includes('two words'));
        assert((await evaluate('document.getElementById("orig-interactor_args").value')).includes('another argument'));
        console.log('Multi-pass GUI: real dialog opens, pre-fills and saves all five settings into the editor session');
    } finally {
        await click_link('View serve.cfg');
        const forget = '[...document.querySelectorAll("input,button")].find(e => e.value === "Forget it")';
        await wait_page(forget);
        await evaluate(forget + '.click()');
        await wait_page('[...document.querySelectorAll("input,button")].some(e => e.value === "View Editing Sessions")');
    }
}

async function test_code_editor() {
    const selector = '#ej-main-submit-tab textarea[name=text_form]';
    await wait_page(`document.querySelector(${JSON.stringify(selector)})?.dataset.ejudgeEditor === '1'`);
    await evaluate(`(() => {
        $('#ej-submit-tabs').tabs('option', 'active', 0);
        const area = document.querySelector(${JSON.stringify(selector)});
        window.editorErrors = [];
        window.addEventListener('error', event => editorErrors.push(event.message));
        const language = area.form.elements.lang_id;
        language.value = [...language.options].find(option => option.text.startsWith('g++ - ')).value;
        language.dispatchEvent(new Event('change'));
        area.value = ${JSON.stringify('#include <iostream>\nint main() {\n    return 0;\n}')};
        area.dispatchEvent(new Event('input'));
        area.focus();
        area.setSelectionRange(area.value.indexOf('return'), area.value.indexOf('return'));
    })()`);
    await wait_page('document.querySelector(".ej-code-highlight .token.keyword")');
    assert(await evaluate(`(() => {
        const area = document.querySelector(${JSON.stringify(selector)});
        const layer = area.parentNode.querySelector('pre');
        const a = getComputedStyle(area), b = getComputedStyle(layer);
        return ['fontFamily','fontSize','lineHeight','paddingTop','paddingLeft','whiteSpace'].every(key => a[key] === b[key]);
    })()`), 'Cursor and highlighted text use different geometry');
    // Use renderer KeyboardEvents, as with the navigation-shortcut regression.
    // This verifies cancellation of browser Tab handling as well as insertion.
    async function key(key, code, modifiers = 0) {
        return evaluate(`(() => {
            const area = document.querySelector(${JSON.stringify(selector)});
            area.focus();
            const event = new KeyboardEvent('keydown', {key:${JSON.stringify(key)}, code:${JSON.stringify(code)},
                shiftKey:${!!(modifiers & 8)}, bubbles:true, cancelable:true});
            return area.dispatchEvent(event);
        })()`);
    }
    assert.equal(await key('Tab', 'Tab'), false);
    assert(await evaluate(`(() => {
        const area = document.querySelector(${JSON.stringify(selector)});
        return document.activeElement === area && area.value.includes('        return');
    })()`), JSON.stringify(await evaluate(`(() => { const area = document.querySelector(${JSON.stringify(selector)}); return { value: area.value, caret: area.selectionStart, active: document.activeElement.tagName, name: document.activeElement.name, visible: area.getClientRects().length, errors: window.editorErrors }; })()`)));
    await key('Tab', 'Tab', 8);
    assert(await evaluate(`document.querySelector(${JSON.stringify(selector)}).value.includes('    return')`));
    await evaluate(`(() => {
        const area = document.querySelector(${JSON.stringify(selector)});
        area.value = 'int main() {}';
        area.setSelectionRange(12, 12);
        area.dispatchEvent(new Event('input'));
    })()`);
    await key('Enter', 'Enter');
    assert.equal(await evaluate(`document.querySelector(${JSON.stringify(selector)}).value`), 'int main() {\n    \n}');
    await evaluate(`(() => {
        const area = document.querySelector(${JSON.stringify(selector)});
        area.value = ${JSON.stringify('first\nsecond\n')};
        area.setSelectionRange(0, area.value.length);
    })()`);
    await key('Tab', 'Tab');
    assert.equal(await evaluate(`document.querySelector(${JSON.stringify(selector)}).value`), '    first\n    second\n');
    await key('Tab', 'Tab', 8);
    assert.equal(await evaluate(`document.querySelector(${JSON.stringify(selector)}).value`), 'first\nsecond\n');
    await key('Escape', 'Escape');
    assert.equal(await key('Tab', 'Tab'), true, 'Editor prevents leaving with Escape then Tab');
    for (const [language, text] of [['cpp', 'int main() { return 0; }'], ['python', 'def solve():\n    return 42'],
                                    ['java', 'public class Main { int value = 42; }'], ['go', 'package main\nfunc main() {}']]) {
        await evaluate(`(() => {
            const area = document.querySelector(${JSON.stringify(selector)});
            const select = area.form.elements.lang_id;
            const option = document.createElement('option');
            option.value = 'editor-test-${language}'; option.text = '${language}';
            select.appendChild(option); select.value = option.value;
            select.dispatchEvent(new Event('change'));
            area.value = ${JSON.stringify(text)};
            area.dispatchEvent(new Event('input'));
        })()`);
        await wait_page('document.querySelector(".ej-code-highlight .token.keyword")');
        assert.equal(await evaluate('document.querySelector(".ej-code-editor code").textContent'), text + '\n');
    }
    await evaluate(`(() => {
        const area = document.querySelector(${JSON.stringify(selector)});
        const select = area.form.elements.lang_id;
        [...select.options].filter(option => option.value.startsWith('editor-test-')).forEach(option => option.remove());
        select.value = [...select.options].find(option => option.text.startsWith('gcc - ')).value;
        select.dispatchEvent(new Event('change'));
        area.value = ${JSON.stringify('#include <stdio.h>\nint main(void) {\n    puts("<script>literal source</script>");\n    return 0;\n}')};
        area.dispatchEvent(new Event('input'));
    })()`);
    await wait_page('document.querySelector(".ej-code-highlight .token.keyword")');
    assert.equal(await evaluate('document.querySelectorAll(".ej-code-editor script").length'), 0);
    assert.deepEqual(await evaluate('window.editorErrors'), []);
    await save('code-editor-desktop');
    for (const width of [768, 390, 320]) {
        await command('Emulation.setDeviceMetricsOverride', { width, height: 900, deviceScaleFactor: 1, mobile: false });
        assert(await evaluate('[...document.querySelectorAll(".ej-code-editor")].filter(e => e.getClientRects().length).every(e => e.getBoundingClientRect().right <= innerWidth)'), 'Editor overflows screen');
        assert(await evaluate('[...document.querySelectorAll("#ej-submit-tabs .ui-tabs-nav li")].every(e => e.getBoundingClientRect().right <= innerWidth)'), 'Submission tabs overflow screen');
        await save_view('code-editor-' + width, width, 900, width <= 390);
        assert(await evaluate(`[...document.querySelectorAll(".ej-code-editor")].filter(e => e.getClientRects().length).every(e => e.getBoundingClientRect().right <= ${width})`));
    }
    await command('Emulation.clearDeviceMetricsOverride');
    console.log('Code editor: C/C++/Python/Java/Go highlighting, Tab, Shift+Tab, multiline indentation, autoindent, keyboard exit and responsive widths passed');
}

async function test_local_drafts(login_name, login_password) {
    const editor = '#ej-main-submit-tab textarea[name=text_form]';
    await wait_page('localDraftEnabled && !!document.querySelector("#ej-main-submit-tab textarea[name=text_form]")');
    assert.equal(await evaluate('document.querySelectorAll(".ej-local-draft, .ej-persistent-draft").length'), 0);
    assert(await evaluate('[...document.scripts].some(script => /unpriv\\.js\\?v=[0-9a-f]{12}$/.test(script.src))'));
    await evaluate(`(() => {
        const textarea = document.querySelector(${JSON.stringify(editor)});
        const language = textarea.form.elements.lang_id;
        language.value = [...language.options].find(option => option.text.startsWith('gcc - ')).value;
        language.dispatchEvent(new Event('change'));
        textarea.value = 'private C draft';
        textarea.dispatchEvent(new Event('input'));
    })()`);
    await setTimeout(650);
    assert(await evaluate('Object.keys(localStorage).some(key => key.startsWith(localDraftPrefix) && key.includes("text_form:"))'));
    assert(await evaluate('[...document.querySelectorAll(".ej-draft-controls")].every(control => control.hidden)'));
    await command('Page.reload');
    await wait_page(`document.querySelector(${JSON.stringify(editor)})?.value === 'private C draft'`);
    await evaluate(`(() => {
        const textarea = document.querySelector(${JSON.stringify(editor)});
        const language = textarea.form.elements.lang_id;
        window.ejudge_test_c_language = language.value;
        language.value = [...language.options].find(option => option.text.startsWith('g++ - ')).value;
        language.dispatchEvent(new Event('change'));
        if (textarea.value !== '') throw new Error('Draft leaked between languages');
        textarea.value = 'private C++ draft';
        textarea.dispatchEvent(new Event('input'));
        language.value = window.ejudge_test_c_language;
        language.dispatchEvent(new Event('change'));
        if (textarea.value !== 'private C draft') throw new Error('C draft was lost');
        textarea.value = 'saved on pagehide';
        textarea.dispatchEvent(new Event('input'));
        const custom = document.getElementById('ej-run-input-form');
        custom.elements.text_form.value = 'custom-test source';
        custom.elements.text_form_input.value = '17 25';
        custom.elements.text_form.dispatchEvent(new Event('input'));
        custom.elements.text_form_input.dispatchEvent(new Event('input'));
    })()`);
    await evaluate('sessionStorage.clear()');
    await command('Page.reload');
    await wait_page(`document.querySelector(${JSON.stringify(editor)})?.value === 'saved on pagehide'`);
    assert.equal(await evaluate('document.querySelector("#ej-run-input-form textarea[name=text_form]").value'), 'custom-test source');
    assert.equal(await evaluate('document.querySelector("#ej-run-input-form textarea[name=text_form_input]").value'), '17 25');
    await click_link('B');
    await wait_page(`document.querySelector(${JSON.stringify(editor)})`);
    assert.equal(await evaluate(`document.querySelector(${JSON.stringify(editor)}).value`), '');
    await click_link('A');
    await wait_page(`document.querySelector(${JSON.stringify(editor)})?.value === 'saved on pagehide'`);
    await evaluate(`(() => {
        const normal = document.querySelector(${JSON.stringify(editor)});
        const key = localDraftPrefix + draftContestId + ':' + normal.dataset.ejudgeDraft + ':text_form:' + normal.form.elements.lang_id.value;
        sessionStorage.setItem(key, 'old tab-local draft');
        localStorage.removeItem(key);
        localDraftEnabled = false;
    })()`);
    await command('Page.reload');
    await wait_page(`document.querySelector(${JSON.stringify(editor)})?.value === 'old tab-local draft'`);
    assert(await evaluate('localDraftEnabled && Object.keys(sessionStorage).every(key => !key.startsWith(localDraftPrefix))'));
    await evaluate(`(() => {
        const original = Storage.prototype.setItem;
        Storage.prototype.setItem = function() {throw new DOMException('Full', 'QuotaExceededError');};
        const textarea = document.querySelector(${JSON.stringify(editor)});
        textarea.value = 'keep this unsaved text';
        localDraftEditors[0].save();
        Storage.prototype.setItem = original;
        if (textarea.value !== 'keep this unsaved text') throw new Error('Storage failure lost code');
    })()`);
    assert(await evaluate('!!document.querySelector(".ej-draft-controls:not([hidden])")'));
    assert(await evaluate('!!document.querySelector("#ej-main-submit-tab input[type=file]")'));
    await evaluate("document.querySelector('#ej-logout a').click()");
    await wait_page('!document.querySelector("#ej-main-submit-tab")');
    assert.equal(await evaluate('Object.keys(localStorage).filter(key => key.startsWith("ejudge-draft-v1:")).length'), 0);
    await submit_login('/client', login_name, login_password);
    await wait_page('document.title.includes("UI test participant") && document.querySelector("#ej-logout")');
    await click_link('A');
    await wait_page(`document.querySelector(${JSON.stringify(editor)}) && localDraftEnabled`);
    assert.equal(await evaluate(`document.querySelector(${JSON.stringify(editor)}).value`), '');
    await evaluate(`(() => {
        document.querySelector(${JSON.stringify(editor)}).value = 'never expose to another account';
        localDraftEditors[0].save();
    })()`);
    await login('/client');
    assert.equal(await evaluate('Object.keys(localStorage).filter(key => key.startsWith("ejudge-draft-v1:") && key.includes("text_form:")).length'), 0);
    await submit_login('/client', login_name, login_password);
    await wait_page('document.title.includes("UI test participant") && document.querySelector("#ej-logout")');
    await click_link('A');
    await wait_page(`document.querySelector(${JSON.stringify(editor)}) && localDraftEnabled`);
    assert.equal(await evaluate(`document.querySelector(${JSON.stringify(editor)}).value`), '');
    console.log('Local drafts: automatic persistent saving, quiet UI, source/input restoration, language/problem/account isolation, old tab migration, quota failure and logout passed');
}

async function test_shortcuts() {
    const problem_url = await evaluate('location.href');
    assert.equal(await evaluate(`document.body.dispatchEvent(new KeyboardEvent('keydown', {
        code: 'Digit3', altKey: true, shiftKey: true, bubbles: true, cancelable: true
    }))`), true);
    await click_link('Settings');
    await wait_page('document.querySelector("#ej-shortcuts")');
    assert.equal(await evaluate('document.querySelector("#ej-shortcuts").checked'), false);
    await evaluate('document.querySelector("#ej-shortcuts").click()');
    await command('Page.navigate', { url: problem_url });
    await wait_page('document.querySelector("#ej-main-submit-tab textarea[name=text_form]")');
    assert(await evaluate(`(() => {
        const textarea = document.querySelector('#ej-main-submit-tab textarea[name=text_form]');
        textarea.focus();
        return textarea.dispatchEvent(new KeyboardEvent('keydown', {
            code: 'Digit3', altKey: true, shiftKey: true, bubbles: true, cancelable: true
        }));
    })()`));
    assert(await evaluate(`(() => {
        const editable = document.createElement('div');
        editable.contentEditable = 'true';
        document.body.appendChild(editable);
        const allowed = editable.dispatchEvent(new KeyboardEvent('keydown', {
            code: 'Digit3', altKey: true, shiftKey: true, bubbles: true, cancelable: true
        }));
        editable.remove();
        return allowed;
    })()`));
    await evaluate(`document.body.dispatchEvent(new KeyboardEvent('keydown', {
        code: 'Digit3', altKey: true, shiftKey: true, bubbles: true, cancelable: true
    }))`);
    await wait_page('document.querySelector("h2")?.textContent.includes("Sent submissions")');
    await click_link('Settings');
    await wait_page('document.querySelector("#ej-shortcuts")?.checked');
    await evaluate('document.querySelector("#ej-shortcuts").click()');
    await command('Page.reload');
    await wait_page('document.querySelector("#ej-shortcuts") && !document.querySelector("#ej-shortcuts").checked');
    await command('Page.navigate', { url: problem_url });
    await wait_page('document.querySelector("#ej-main-submit-tab input[type=file]")');
    console.log('Shortcuts: opt-in, navigation, editable fields and disabling passed');
}

async function test_notifications() {
    const problem_url = await evaluate('location.href');
    await click_link('Settings');
    await wait_page('document.querySelector("#ej-notifications")');
    assert.equal(await evaluate('document.querySelector("#ej-notifications").checked'), false);
    await command('Browser.grantPermissions', { origin: base_url, permissions: ['notifications'] });
    await evaluate(`(() => {
        const NativeNotification = window.Notification;
        window.ejudge_test_notifications = [];
        window.ejudge_test_permission_requests = 0;
        function ObservedNotification(title, options) {
            const notification = new NativeNotification(title, options);
            window.ejudge_test_notifications.push({ title, options });
            return notification;
        }
        Object.defineProperty(ObservedNotification, 'permission', {get() { return NativeNotification.permission; }});
        ObservedNotification.requestPermission = function() {
            ++window.ejudge_test_permission_requests;
            return NativeNotification.requestPermission();
        };
        window.Notification = ObservedNotification;
        document.querySelector('#ej-notifications').click();
    })()`);
    await wait_page('browserNotificationsEnabled');
    assert.equal(await evaluate('ejudge_test_permission_requests'), 1);
    const state = await evaluate(`(async () => {
        const url = new URL(script_name, location.href);
        url.search = new URLSearchParams({SID, action: NEW_SRV_ACTION_JSON_USER_STATE});
        const original = await (await fetch(url)).json();
        url.searchParams.set('notify', '1');
        url.searchParams.set('clar_cursor', '-1');
        const enabled = await (await fetch(url)).json();
        updateBrowserNotifications(enabled);
        return {original, enabled};
    })()`);
    assert.equal(state.original.notifications, undefined);
    assert.equal(state.enabled.notifications.messages, 0);
    assert.equal(state.enabled.notifications.announcements, 0);
    assert.equal(await evaluate('ejudge_test_notifications.length'), 0);
    await evaluate(`(() => {
        updateBrowserNotifications({z: 1});
        if (ejudge_test_notifications.length) throw new Error('Foreground notification shown');
        Object.defineProperty(document, 'hidden', {configurable: true, get() { return true; }});
        updateBrowserNotifications({x: 1});
        updateBrowserNotifications({z: 1});
        updateBrowserNotifications({z: 1});
        updateBrowserNotifications({notifications: {cursor: browserNotificationCursor, messages: 1, announcements: 1}});
    })()`);
    const notifications = await evaluate('ejudge_test_notifications');
    assert.equal(notifications.length, 3);
    assert.equal(new Set(notifications.map(item => item.options.tag)).size, 3);
    assert(notifications.every(item => item.title === 'Ejudge' && item.options.silent));
    await evaluate('document.querySelector("#ej-notifications").click()');
    assert.equal(await evaluate('browserNotificationsEnabled'), false);
    assert.equal(await evaluate('browserActiveNotifications.length'), 0);
    await evaluate('updateBrowserNotifications({z: 1, notifications: {cursor: 0, messages: 1, announcements: 1}})');
    assert.equal(await evaluate('ejudge_test_notifications.length'), 3);
    await command('Page.reload');
    await wait_page('document.querySelector("#ej-notifications")');
    assert.equal(await evaluate('document.querySelector("#ej-notifications").checked'), false);
    await command('Browser.setPermission', { origin: base_url, permission: { name: 'notifications' }, setting: 'denied' });
    await evaluate('document.querySelector("#ej-notifications").click()');
    await wait_page('!document.querySelector("#ej-notifications").checked && document.getElementById("ej-notification-status").textContent.includes("not granted")');
    assert.equal(await evaluate('browserNotificationsEnabled'), false);
    await command('Page.navigate', { url: problem_url });
    await wait_page('document.querySelector("#ej-main-submit-tab input[type=file]")');
    console.log('Notifications: explicit permission, unchanged original JSON, baseline, actual browser API, background events, verdict deduplication and disabling passed');
}

async function test_participant(source_path) {
    const target = new URL(base_url);
    assert((target.hostname === '127.0.0.1' && target.port === '18090')
        || (target.hostname === 'localhost' && target.port === '18091'));
    const login_name = `ui_test_${randomBytes(5).toString('hex')}`;
    const login_password = randomBytes(16).toString('hex');
    const source = await readFile(source_path, 'utf8');

    await click_link('Users');
    await wait_page('document.body.innerText.includes("User creation operations")');
    await click_link('[User creation operations]');
    await click_link('Create one new user');
    await wait_page('document.querySelector("#CreateForm input[name=other_login]")');
    await evaluate(`(() => {
        const form = document.querySelector('#CreateForm');
        form.elements.other_login.value = ${JSON.stringify(login_name)};
        form.elements.reg_password1.value = form.elements.reg_password2.value = ${JSON.stringify(login_password)};
        form.elements.send_email.checked = false;
        form.elements.reg_cnts_create.click();
        form.elements.other_contest_id_1.value = '1';
        if (form.elements.other_contest_id_2) form.elements.other_contest_id_2.value = '1';
        form.elements.cnts_status.value = '0';
        form.elements.cnts_name.value = 'UI test participant';
        form.elements.cnts_use_reg_passwd.click();
        form.querySelector('input[type=submit], button[type=submit]').click();
    })()`);
    await wait_page('!document.querySelector("#CreateForm") && !/Error:/i.test(document.title)');

    await submit_login('/client', login_name, login_password);
    await wait_page('document.title.includes("UI test participant") && document.body.innerText.includes("Logout")');
    await click_link('A');
    await wait_page('document.querySelector("#ej-main-submit-tab input[type=file][name=file]")');
    await check_controls(['Language', 'File', 'Send!']);
    await save('contestant-task-a-desktop');
    if (process.env.EJUDGE_TEST_DRAFTS === '1') await test_local_drafts(login_name, login_password);
    if (process.env.EJUDGE_TEST_CODE_EDITOR === '1') await test_code_editor();
    if (process.env.EJUDGE_TEST_SHORTCUTS === '1') await test_shortcuts();
    if (process.env.EJUDGE_TEST_NOTIFICATIONS === '1') await test_notifications();
    if (process.env.EJUDGE_TEST_CUSTOM_INPUT === '1' && await evaluate('!!document.getElementById("ej-run-input-form")')) {
        await evaluate(`(() => {
            $('#ej-submit-tabs').tabs('option', 'active', 1);
            const form = document.getElementById('ej-run-input-form');
            form.elements.lang_id.value = [...form.elements.lang_id.options].find(option => option.text.startsWith('gcc - ')).value;
            form.elements.lang_id.dispatchEvent(new Event('change'));
            form.elements.text_form.value = ${JSON.stringify(source)};
            form.elements.text_form_input.value = '17 25\\n';
            form.elements.text_form.dispatchEvent(new Event('input'));
            form.elements.text_form_input.dispatchEvent(new Event('input'));
            form.querySelector('input[type=submit],button[type=submit]').click();
        })()`);
        await wait_page('document.getElementById("ej-submit-output").textContent.trim() === "42"');
        assert(await evaluate('document.getElementById("ej-submit-exit").textContent.includes("Exit code: 0")'));
        await evaluate('sessionStorage.clear()');
        await command('Page.reload');
        await wait_page('document.querySelector("#ej-run-input-form textarea[name=text_form_input]")?.value === "17 25\\n"');
        assert.equal(await evaluate('document.querySelector("#ej-run-input-form textarea[name=text_form]").value'), source);
        await evaluate(`(() => {
            $('#ej-submit-tabs').tabs('option', 'active', 1);
            const normal = document.querySelector('#ej-main-submit-tab textarea[name=text_form]');
            normal.value = 'keep this unsent draft';
            const original = window.confirm;
            window.confirm = () => false;
            document.querySelector('#ej-run-input-form .ej-transfer-code').click();
            if (normal.value !== 'keep this unsent draft') throw new Error('Cancel overwrote the other draft');
            window.confirm = () => true;
            document.querySelector('#ej-run-input-form .ej-transfer-code').click();
            window.confirm = original;
            if (normal.value !== ${JSON.stringify(source)}) throw new Error('Test code was not transferred');
            if (normal.form.elements.file.files.length) throw new Error('A file would override the transferred code');
            document.querySelector('#ej-main-submit-tab .ej-transfer-code').click();
            if (document.querySelector('#ej-run-input-form textarea[name=text_form]').value !== normal.value) throw new Error('Reverse transfer failed');
            $('#ej-submit-tabs').tabs('option', 'active', 0);
        })()`);
        console.log('Browser workflow: real custom-input result 42, persistent source/input restoration and explicit code transfer passed');
        for (const width of [1440, 768, 390, 320]) {
            await command('Emulation.setDeviceMetricsOverride', {width, height: 900, deviceScaleFactor: 1, mobile: false});
            await evaluate("$('#ej-submit-tabs').tabs('option', 'active', 1); true");
            await evaluate('document.querySelector("#ej-run-input-form textarea[name=text_form]").scrollIntoView({block: "start"})');
            const controls_fit = await evaluate(`[...document.querySelectorAll('#ej-run-input-form textarea, #ej-run-input-form .ej-transfer-code, #ej-run-input-form .ej-draft-controls')].every(element => {
                const box = element.getBoundingClientRect();
                return box.left >= 0 && box.right <= innerWidth;
            })`);
            assert(controls_fit, 'Own-input editor controls do not fit at width ' + width);
            await save('browser-code-editor-' + width, width, 900);
        }
        await command('Emulation.clearDeviceMetricsOverride');
        await evaluate("$('#ej-submit-tabs').tabs('option', 'active', 0); scrollTo(0, 0); true");
    }

    await evaluate(`(() => {
        const input = document.querySelector('#ej-main-submit-tab input[type=file][name=file]');
        const form = input.form;
        const language = [...form.elements.lang_id.options].find(option => option.text.startsWith('gcc - '));
        if (!language) throw new Error('GNU C is missing from the submit form');
        form.elements.lang_id.value = language.value;
        if (${JSON.stringify(process.env.EJUDGE_TEST_CUSTOM_INPUT === '1')}) {
            if (form.elements.text_form.value !== ${JSON.stringify(source)}) throw new Error('The tested code must be submitted unchanged');
            if (input.files.length) throw new Error('Text submission unexpectedly contains a source file');
        } else {
            const files = new DataTransfer();
            files.items.add(new File([${JSON.stringify(source)}], 'add.c', { type: 'text/x-csrc' }));
            input.files = files.files;
        }
        window.ejudge_test_submitting = true;
        form.querySelector('input[type=submit], button[type=submit]').click();
    })()`);
    await wait_page('!window.ejudge_test_submitting && document.body.innerText.includes("Submissions")');
    const submissions = 'document.querySelector("h2")?.textContent.includes("Sent submissions")';
    if (!await evaluate(submissions)) await click_link('Submissions');
    await wait_page(submissions);
    const accepted = '[...document.querySelectorAll("tr")].some(row => row.innerText.includes("gcc") && /\\b(?:OK|Accepted)\\b/i.test(row.innerText))';
    for (let attempt = 0; attempt < 10 && !await evaluate(accepted); ++attempt) {
        await setTimeout(1000);
        await command('Page.reload');
        await wait_page(submissions);
    }
    await wait_page(accepted);
    await save('contestant-submissions-desktop');

    await submit_login('/serve-control', login_name, login_password);
    await wait_page('/denied|invalid|failed|forbidden/i.test(document.body.innerText) && !document.body.innerText.includes("Edit settings")');
    console.log('Ordinary participant submitted a solution in the browser and could not enter serve-control');
}
try {
    await mkdir(destination, { recursive: true });
    await command('Page.enable');
    await command('Network.enable');
    await command('Network.setCacheDisabled', { cacheDisabled: process.env.EJUDGE_TEST_CACHE_ENABLED !== '1' });
    await command('Page.navigate', { url: `${base_url}/new-register?locale_id=0` });
    await wait_page('/Test contest/i.test(document.body.innerText)');
    await check_controls(['Test contest', 'Registration mode']);
    await save('contests-desktop');
    await save('contests-mobile', 390, 820, true);
    await command('Emulation.clearDeviceMetricsOverride');
    await choose_locale(1, 'Выбор турнира');
    await check_controls(['Режим регистрации']);
    await save('contests-russian-desktop');
    await choose_locale(2, 'Contest selection');
    await choose_locale(3, 'Contest selection');
    await choose_locale(0, 'Contest selection');
    await login('/client');
    await check_controls(['Submissions', 'Standings', 'Settings']);
    await save('contestant-desktop');
    await login('/judge');
    await check_controls(['Filter expression', 'Run ID', 'Source', 'Report']);
    await save('jury-desktop');
    await login('/serve-control');
    await check_controls(['View details', 'Edit users', 'Edit settings', 'Edit tests']);
    await save('administration-desktop');
    if (process.env.EJUDGE_TEST_MULTIPASS_GUI === '1') await test_multipass_gui();
    if (process.env.EJUDGE_TEST_SOURCE) await test_participant(process.env.EJUDGE_TEST_SOURCE);
    console.log('Captured contest list, contestant, jury and administration pages');
} finally {
    socket.close();
}
