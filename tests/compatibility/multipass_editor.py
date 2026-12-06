#!/usr/bin/env python3
# Copyright (C) 2026 Ejudge fork contributors.
# Modified by Artem Mirijanyan.
# Distributed under the GNU GPL, version 2 or any later version.

"""Check parsing and non-destructive editor round trip of multi-pass fields."""

import hashlib
from html import unescape
from html.parser import HTMLParser
import http.cookiejar
import json
import os
from pathlib import Path
import re
import socket
import sys
import urllib.parse
import urllib.request


class Page(HTMLParser):
    def __init__(self, source):
        super().__init__()
        self.forms, self.links = [], []
        self.form, self.link = None, None
        self.feed(source)

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == 'form':
            self.form = {'action': attrs.get('action', ''), 'fields': {}}
            self.forms.append(self.form)
        elif tag == 'input' and self.form is not None and attrs.get('name'):
            self.form['fields'][attrs['name']] = attrs.get('value', '')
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
    grader = '--grader' in sys.argv
    contest = '5' if grader else '4'
    root = Path('/home/judges') / ('00000' + contest)
    assert (root / ('.grader-fixture' if grader else '.run-twice-fixture')).exists()
    paths = [root / 'conf/serve.cfg', Path('/home/judges/data/contests') / ('00000' + contest + '.xml')]
    before = [hashlib.sha256(path.read_bytes()).digest() for path in paths]
    base = 'http://localhost:18091'
    client = urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def request(url, data=None):
        req = urllib.request.Request(urllib.parse.urljoin(base, url),
                                     data=urllib.parse.urlencode(data).encode() if data else None)
        if data:
            req.add_header('Origin', base)
        with client.open(req, timeout=30) as response:
            return response.geturl(), response.read().decode()

    def submit(url, selected):
        return request(urllib.parse.urljoin(url, selected['action']), selected['fields'])

    url, source = request('/serve-control?locale_id=0')
    selected = next(form for form in Page(source).forms if 'password' in form['fields'])
    selected['fields'].update(login='ejudge', password='ejudge')
    url, source = submit(url, selected)
    settings = next(href for href, label in Page(source).links if label.strip() == 'Settings'
                    and urllib.parse.parse_qs(urllib.parse.urlsplit(href).query).get('contest_id') == [contest])
    url, source = request(urllib.parse.urljoin(url, settings))
    assert 'Continue in this session' not in source, 'Preserved an existing editing session; retry after closing it'
    cleanup_url, cleanup_form = url, next(form for form in Page(source).forms if 'Forget it' in form['fields'].values())
    try:
        assert 'cannot be edited' not in source and 'Parsing of' not in source, source[:500]
        href = next(href for href, label in Page(source).links if label.strip() == 'View serve.cfg')
        url, source = request(urllib.parse.urljoin(url, href))
        preview = unescape(re.search(r'<pre>(.*?)</pre>', source, re.S).group(1))
        if not grader:
            assert re.search(r'run_count\s*=\s*11\b', preview), 'Editor dropped run_count'
            assert re.search(r'checker_protocol\s*=\s*"multipass"', preview), 'Editor dropped checker_protocol'
            assert re.search(r'checker_args\s*=\s*"case_sensitive"', preview), 'Editor dropped checker_args'
            print('PASS: contest 4 opens; preview preserves run_count, checker_protocol and checker_args')
        href = next(href for href, label in Page(source).links if label.strip() == 'Problems (serve.cfg)')
        url, source = request(urllib.parse.urljoin(url, href))
        href = next(href for href, label in Page(source).links
                    if urllib.parse.parse_qs(urllib.parse.urlsplit(href).query).get('prob_id') == ['1'])
        url, source = request(urllib.parse.urljoin(url, href))
        assert '<s:' not in source, 'CSP tag leaked into HTML or JavaScript'
        if grader:
            assert 'orig-custom_compile_cmd' in source and 'orig-extra_src_dir' in source
            selected = next(form for form in Page(source).forms if 'custom_compile_cmd' in form['fields'])
            fields = dict(selected['fields'])
            fields.update(prob_id='1', custom_lang_name='C++17 grader', custom_compile_cmd='compile-grader', custom_compile_cmd_dflt='0',
                          extra_src_dir=str(root / 'problems/L/grader'), extra_src_dir_dflt='0')
            _, response = request(urllib.parse.urljoin(url, selected['action']), fields)
            assert json.loads(response)['retval'] == 0
            href = next(href for href, label in Page(source).links if label.strip() == 'View serve.cfg')
            url, source = request(urllib.parse.urljoin(url, href))
            preview = unescape(re.search(r'<pre>(.*?)</pre>', source, re.S).group(1))
            assert 'custom_compile_cmd = "compile-grader"' in preview
            assert 'custom_lang_name = "C++17 grader"' in preview
            assert 'extra_src_dir = "' + str(root / 'problems/L/grader') + '"' in preview
            print('PASS: grader GUI edits compile command/source directory; cancellation preserves configuration')
            return
        assert 'orig-run_count' in source and 'edit-checker_protocol' in source, re.sub('<[^>]*>', '', source)[-1200:]
        selected = next(form for form in Page(source).forms if 'run_count' in form['fields'])
        endpoint = urllib.parse.urljoin(url, selected['action'])
        fields = dict(selected['fields'])
        fields.update(prob_id='1', run_count='2', run_count_dflt='0', use_stdin='1', use_stdout='1',
                      interactor_runs='1 2', interactor_runs_dflt='0', checker_protocol='polygon',
                      checker_args='"first argument" second', interactor_args='"with spaces" third')
        def save(values):
            _, response = request(endpoint, values)
            return json.loads(response)
        def preview_page():
            href = next(href for href, label in Page(source).links if label.strip() == 'View serve.cfg')
            page_url, html = request(urllib.parse.urljoin(url, href))
            text = unescape(re.search(r'<pre>(.*?)</pre>', html, re.S).group(1))
            return page_url, html, text
        assert save(fields)['retval'] == 0
        _, _, preview = preview_page()
        assert re.search(r'run_count\s*=\s*2\b', preview)
        assert '1 2' in preview and 'first argument' in preview and 'with spaces' in preview
        assert re.search(r'checker_protocol\s*=\s*"polygon"', preview)
        for changes in ({'run_count': '0'}, {'run_count': '65'}, {'interactor_runs': '3'},
                        {'interactor_runs': 'one'}, {'checker_protocol': 'unknown'}):
            assert save(dict(fields, **changes))['retval'] < 0, changes
            assert preview_page()[2] == preview, 'Invalid settings changed the editing state'
        assert save(dict(fields, run_count='1', interactor_runs='1', checker_protocol='ejudge'))['retval'] == 0
        assert re.search(r'run_count\s*=\s*1\b', preview_page()[2]), 'Explicit ordinary execution was lost'
        assert save(dict(fields, run_count_dflt='1', interactor_runs_dflt='1', checker_protocol='',
                         checker_args='', interactor_args=''))['retval'] == 0
        assert not re.search(r'^run_count\s*=', preview_page()[2], re.M), 'Default was not restored'
        url, source, _ = preview_page()
        print('PASS: GUI form edits all five fields, quoted arguments survive; invalid values leave state unchanged')

    finally:
        submit(cleanup_url, cleanup_form)
        assert before == [hashlib.sha256(path.read_bytes()).digest() for path in paths], 'Configuration changed'


if __name__ == '__main__':
    main()
