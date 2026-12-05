#!/usr/bin/env python3
# Copyright (C) 2026 Ejudge fork contributors.
# Modified by Artem Mirijanyan.
# Distributed under the GNU GPL, version 2 or any later version.

"""Exercise only this test's editor sessions on the native statement fixture."""

import hashlib
from html.parser import HTMLParser
import http.cookiejar
import os
from pathlib import Path
import re
import socket
import urllib.parse
import urllib.request


class Page(HTMLParser):
    def __init__(self, source):
        super().__init__()
        self.forms = []
        self.links = []
        self.form = None
        self.link = None
        self.feed(source)

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == 'form':
            self.form = {'action': attrs.get('action', ''), 'fields': []}
            self.forms.append(self.form)
        elif tag == 'input' and self.form is not None:
            self.form['fields'].append(attrs)
        elif tag == 'a':
            self.link = [attrs.get('href', ''), '']
            self.links.append(self.link)

    def handle_endtag(self, tag):
        if tag == 'form':
            self.form = None
        elif tag == 'a':
            self.link = None

    def handle_data(self, data):
        if self.link is not None:
            self.link[1] += data


def main():
    if os.geteuid() != 0 or socket.gethostname() != 'colima-ejudge-jplag-app':
        raise SystemExit('Run only in the dedicated native application fixture')
    if not Path('/home/judges/000003/.statement-fixture').exists():
        raise SystemExit('Statement fixture is required; do not use a real contest')
    base = 'http://localhost:18091'
    paths = [Path('/home/judges/data/contests/000003.xml'), Path('/home/judges/000003/conf/serve.cfg')]
    before = [hashlib.sha256(path.read_bytes()).digest() for path in paths]

    def browser():
        jar = http.cookiejar.CookieJar()
        return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar)), jar

    def request(client, url, data=None):
        req = urllib.request.Request(urllib.parse.urljoin(base, url),
                                     data=urllib.parse.urlencode(data).encode() if data is not None else None)
        if data is not None:
            req.add_header('Origin', base)
        with client.open(req, timeout=30) as response:
            return response.geturl(), response.read().decode()

    def form(source, label):
        return next(item for item in Page(source).forms
                    if any(field.get('type') == 'submit' and field.get('value') == label
                           for field in item['fields']))

    def submit(client, page, selected, label=None, extra=None):
        data = {}
        for field in selected['fields']:
            if not field.get('name'):
                continue
            if field.get('type') == 'submit' and label is not None and field.get('value') != label:
                continue
            if field.get('type') in ('checkbox', 'radio') and 'checked' not in field:
                continue
            data[field['name']] = field.get('value', '')
        data.update(extra or {})
        return request(client, urllib.parse.urljoin(page, selected['action']), data)

    def login(client):
        url, source = request(client, '/serve-control?locale_id=0')
        selected = next(item for item in Page(source).forms
                        if any(field.get('name') == 'password' for field in item['fields']))
        url, source = submit(client, url, selected, extra={'login': 'ejudge', 'password': 'ejudge'})
        assert 'SID=' in url, 'Synthetic administrator login failed'
        settings = next(href for href, text in Page(source).links if text.strip() == 'Settings'
                        and urllib.parse.parse_qs(urllib.parse.urlsplit(href).query).get('contest_id') == ['3'])
        return url, source, urllib.parse.urljoin(url, settings)

    def sessions(client, main_url):
        url, source = request(client, main_url)
        selected = form(source, 'View Editing Sessions')
        return submit(client, url, selected, 'View Editing Sessions')

    def fixture_rows(source):
        result = []
        for row in re.findall(r'<tr\b[^>]*>(.*?)</tr>', source, re.S):
            cells = re.findall(r'<td\b[^>]*>(.*?)</td>', row, re.S)
            if len(cells) != 8:
                continue
            settings = re.sub('<[^>]*>', '', cells[5]).strip()
            tests = re.sub('<[^>]*>', '', cells[6]).strip()
            if '3' in (settings, tests):
                result.append(form(row, 'Clear session'))
        return result

    first, first_jar = browser()
    second, second_jar = browser()
    first_main, _, first_settings = login(first)
    second_main, _, second_settings = login(second)
    _, source = sessions(first, first_main)
    assert not fixture_rows(source), 'Fixture is already being edited; existing sessions were preserved'
    owned = []
    for url, jar in ((first_main, first_jar), (second_main, second_jar)):
        sid = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)['SID'][0]
        key = next(cookie.value for cookie in jar if cookie.name == 'EJSID')
        owned.append((sid, key))
    try:
        _, source = request(first, first_settings)
        assert 'another session' not in source, 'Could not open the fixture editor'
        url, source = request(second, second_settings)
        selected = form(source, 'Continue in this session')
        _, source = submit(second, url, selected, 'Continue in this session')
        assert 'Continue in this session' not in source, 'Continue did not transfer editing'
        url, source = sessions(first, first_main)
        rows = fixture_rows(source)
        assert len(rows) == 1, 'Expected exactly one fixture editing session'
        selected = rows[0]
        fields = {field.get('name'): field.get('value') for field in selected['fields']}
        assert 'other_client_key' in fields, 'Clear-session form omits the required client key'
        _, source = submit(first, url, selected, 'Clear session')
        _, source = sessions(first, first_main)
        assert not fixture_rows(source), 'Clear session left the fixture locked'
        _, source = request(first, first_settings)
        assert 'Continue in this session' not in source, 'The fixture could not be reopened after clearing'
        print('PASS: Continue transfers editing; Clear session releases it; the fixture can be reopened')
    finally:
        # Clear only the two exact sessions created by this test, even if an old
        # installed form is missing the field under regression.
        url, source = sessions(first, first_main)
        selected = rows[0] if 'rows' in locals() and rows else None
        if selected is None:
            current = fixture_rows(source)
            selected = current[0] if current else None
        if selected is not None:
            for sid, key in owned:
                submit(first, url, selected, 'Clear session',
                       {'other_session_id': sid, 'other_client_key': key})
        assert before == [hashlib.sha256(path.read_bytes()).digest() for path in paths], 'Fixture files changed'


if __name__ == '__main__':
    main()
