#!/usr/bin/env python3
# Copyright (C) 2026 Ejudge fork contributors.
# Modified by Artem Mirijanyan.
# Distributed under the GNU GPL, version 2 or any later version.

"""Check Antiplagiat's normal role/session lifecycle on the native fixture."""

from html.parser import HTMLParser
import http.cookiejar
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import urllib.parse
import urllib.request


class Links(HTMLParser):
    def __init__(self, source):
        super().__init__()
        self.links = []
        self.link = None
        self.feed(source)

    def handle_starttag(self, tag, attributes):
        if tag == 'a':
            self.link = [dict(attributes).get('href', ''), '']
            self.links.append(self.link)

    def handle_endtag(self, tag):
        if tag == 'a':
            self.link = None

    def handle_data(self, text):
        if self.link is not None:
            self.link[1] += text


def main():
    if os.geteuid() != 0 or socket.gethostname() != 'colima-ejudge-jplag-app':
        raise SystemExit('Run only in the dedicated native application fixture')
    base = 'http://localhost:18091'

    def client():
        return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def request(browser, url, data=None):
        req = urllib.request.Request(urllib.parse.urljoin(base, url),
                                     data=urllib.parse.urlencode(data).encode() if data is not None else None)
        if data is not None:
            req.add_header('Origin', base)
        with browser.open(req, timeout=30) as response:
            return response.geturl(), response.read().decode()

    def login(role, contest=1):
        browser = client()
        url, source = request(browser, ('/judge' if role == 5 else '/master') + '?contest_id=' + str(contest), {
            'contest_id': contest, 'login': 'ejudge', 'password': 'ejudge',
            'role': role, 'action': 2, 'locale_id': 0})
        assert urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).get('SID'), 'Fixture login failed'
        return browser, url, source

    admin, main_url, source = login(6)
    page_url = urllib.parse.urljoin(main_url, next(href for href, label in Links(source).links
                                                if label.strip() == 'Antiplagiat'))
    _, source = request(admin, page_url)
    assert 'name="threshold"' in source and 'Analysis history' in source
    assert '<select name="contest_id"' not in source and 'Open contest' not in source
    assert 'JPlag' not in source and 'github.com/jplag' not in source.lower()
    reports = [urllib.parse.urljoin(page_url, href) for href, label in Links(source).links
               if label.strip() == 'Open report']
    for href, label in Links(source).links:
        if 'job_id=' not in href:
            continue
        _, details = request(admin, urllib.parse.urljoin(page_url, href))
        reports = [urllib.parse.urljoin(page_url, url) for url, text in Links(details).links
                   if text.strip() == 'Open report']
        if reports:
            break
    assert reports, 'Prepare a finished synthetic analysis first'
    for url in reports:
        # Read only headers/a small prefix of the authenticated binary report.
        with admin.open(url, timeout=30) as response:
            assert response.headers.get('Content-Type') == 'application/zip'
            assert response.read(2) == b'PK'
    # History must remain on disk; session expiry must not erase jury work.
    before = sorted(str(path) for path in Path('/home/judges/000001/var').rglob('state.json'))
    judge, judge_url, judge_source = login(5)
    assert not any(label.strip() == 'Antiplagiat' for _, label in Links(judge_source).links)
    judge_sid = urllib.parse.parse_qs(urllib.parse.urlsplit(judge_url).query)['SID'][0]
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(page_url).query)
    query['SID'] = [judge_sid]
    _, denied = request(judge, '/master?' + urllib.parse.urlencode(query, doseq=True))
    assert 'name="threshold"' not in denied and 'Analysis history' not in denied
    for report in reports:
        parsed = urllib.parse.urlsplit(report)
        params = urllib.parse.parse_qs(parsed.query)
        params['SID'] = [judge_sid]
        denied_url = urllib.parse.urlunsplit(('', '', parsed.path, urllib.parse.urlencode(params, doseq=True), ''))
        with judge.open(urllib.parse.urljoin(base, denied_url), timeout=30) as response:
            assert response.headers.get('Content-Type') != 'application/zip'
    _, denied = request(client(), page_url)
    assert 'name="threshold"' not in denied and 'Analysis history' not in denied
    _, source = request(admin, page_url)
    assert 'Analysis history' in source, 'Another login affected the active administrator session'
    if Path('/home/judges/000005/.grader-fixture').exists():
        fixture, fixture_main, fixture_source = login(6, 5)
        fixture_page = urllib.parse.urljoin(fixture_main, next(href for href, label in Links(fixture_source).links
                                                            if label.strip() == 'Antiplagiat'))
        with tempfile.TemporaryDirectory(prefix='antiplagiat-finished-contest-') as name:
            password, session = Path(name) / 'password', Path(name) / 'session'
            password.write_text('ejudge\n')
            password.chmod(0o600)
            def command(*args):
                return subprocess.check_output(['/opt/ejudge/bin/ejudge-contests-cmd', '5', *map(str,args)],
                                               text=True, timeout=30).strip()
            command('master-login', '-f', session, 'ejudge', password)
            if command('get-contest-status', session) == 'running':
                command('stop-contest', session)
                try:
                    _, finished = request(fixture, fixture_page)
                    assert 'Analysis history' in finished and 'name="threshold"' in finished
                finally:
                    command('continue-contest', session)
                print('PASS: ending the synthetic contest does not expire its administrator Antiplagiat page')
    logout = next(href for href, label in Links(source).links if label.strip() == 'Logout')
    request(admin, urllib.parse.urljoin(page_url, logout))
    for url in [page_url, *reports]:
        _, denied = request(admin, url)
        assert 'Analysis history' not in denied and 'name="threshold"' not in denied
        assert 'submission_id' not in denied
    assert before == sorted(str(path) for path in Path('/home/judges/000001/var').rglob('state.json'))
    print('PASS: administrator session remains usable; judge/anonymous denied; logout revokes page access; history preserved')


if __name__ == '__main__':
    main()
