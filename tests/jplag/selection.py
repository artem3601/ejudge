#!/usr/bin/env python3
# Copyright (C) 2026 Ejudge fork contributors.
# Modified by Artem Mirijanyan.
# Distributed under the GNU GPL, version 2 or any later version.

"""Regress short sources, partial reports, native filters and automatic parsers."""

import html
import http.cookiejar
import io
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request
import zipfile


def main():
    if os.geteuid() != 0 or socket.gethostname() != 'colima-ejudge-jplag-app':
        raise SystemExit('Run only in the dedicated local application fixture')
    accounts = json.loads(Path('/tmp/ejudge-jplag-fixture-auth.json').read_text())
    fixture = json.loads(Path('/tmp/ejudge-jplag-fixture.json').read_text())
    cache_file = Path('/tmp/ejudge-antiplagiat-selection.json')
    cache = json.loads(cache_file.read_text()) if cache_file.exists() else {}
    cli = '/opt/ejudge/bin/ejudge-contests-cmd'
    with tempfile.TemporaryDirectory(prefix='antiplagiat-selection-') as name:
        root = Path(name)
        def command(*args):
            return subprocess.check_output([cli, '1', *map(str, args)], text=True, timeout=30).strip()
        password = root / 'password'
        password.write_text('ejudge\n')
        password.chmod(0o600)
        admin, team = root / 'admin', root / 'team'
        command('master-login', '-f', admin, 'ejudge', password)
        sources = {
            'short': ('gcc', '#include <stdio.h>\nint main(void) { int a,b; scanf("%d%d",&a,&b); printf("%d\\n",a+b); return 0; }\n'),
            'text': ('perl', 'use strict;\nuse warnings;\nmy $input = do { local $/; <STDIN> };\nmy @numbers = grep { length($_) } split(/\\s+/, $input);\nmy ($left, $right) = @numbers;\nmy $sum = $left + $right;\nfor (my $i = 0; $i < 3; ++$i) { $sum += $i; $sum -= $i; }\nprint "$sum\\n";\n')
        }
        for key, (language, source) in sources.items():
            if key not in cache:
                cache[key] = []
                for login in ('jplag_one', 'jplag_two'):
                    password.write_text(accounts[login] + '\n')
                    command('team-login', '-f', team, login, password)
                    path = root / ('solution.c' if language == 'gcc' else 'solution.pl')
                    path.write_text(source + ('// ' if language == 'gcc' else '# ') + secrets.token_hex(8) + '\n')
                    cache[key].append(int(command('team-submit-run', team, 'A', language, path)))
                cache_file.write_text(json.dumps(cache))
            for run in cache[key]:
                for _ in range(120):
                    status = command('run-status', admin, run).split(';')[6]
                    if status not in ('CQ', 'CG', 'RU', 'PD'):
                        break
                    time.sleep(0.25)
                assert status == 'OK', (key, run, status)
    base = 'http://localhost:18091'
    client = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    def request(query, data=None):
        req = urllib.request.Request(base + '/new-master?' + urllib.parse.urlencode(query),
                                     data=urllib.parse.urlencode(data).encode() if data is not None else None)
        if data is not None:
            req.add_header('Origin', base)
        with client.open(req, timeout=30) as response:
            return response.geturl(), response.read().decode()
    url, main_page = request({'contest_id': 1}, {'contest_id': 1, 'login': 'ejudge', 'password': 'ejudge', 'role': 6, 'action': 2, 'locale_id': 0})
    sid = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)['SID'][0]
    link = re.search(r'href="([^"]+)"[^>]*>\s*Antiplagiat\s*</a>', main_page)[1]
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(html.unescape(link)).query))
    _, page = request(query)
    assert 'name="parser_' not in page
    assert 'Best submissions use Ejudge' not in page and 'Languages come from this contest' not in page
    form = re.search(r'<form method="post".*?</form>', page, re.S)[0]
    start_action = re.search(r'name="action" value="(\d+)"', form)[1]
    created = []

    def analyze(ids, languages, minimum=0, expected='finished', extra=None):
        post = {'SID': sid, 'action': start_action, 'problem_1': 1, 'threshold': 70, 'minimum_tokens': minimum,
                'run_ids': ' '.join(map(str, ids))}
        post.update({'language_' + str(language): 1 for language in languages})
        if extra:
            post.update(extra)
        url, _ = request(query, post)
        job_id = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)['job_id'][0]
        created.append(job_id)
        directory = Path('/home/judges/000001/var/jplag') / job_id
        for _ in range(300):
            _, body = request(dict(query, job_id=job_id))
            state = json.loads((directory / 'state.json').read_text())
            if state['state'] in ('finished', 'partial', 'failed', 'interrupted'):
                break
            time.sleep(.2)
        assert state['state'] == expected, (state['state'], state.get('message'))
        return job_id, state, body, directory

    short_id, state, body, _ = analyze(cache['short'], [2], expected='failed')
    assert state['errors'][0]['reason'] == 'too_short'
    assert 'Try 5 tokens' in body and 'JPlag diagnostics' in body and 'minimum match length' in body
    all_ids = fixture['runs'] + cache['short'] + cache['text']
    partial_id, state, body, _ = analyze(all_ids, [2, 3, 14], expected='partial')
    assert len(state['reports']) == 2 and len(state['errors']) == 1, state
    assert {report['language'] for report in state['reports']} == {'cpp', 'text'}
    assert 'How to read reports' in body and 'jplag_one' in body and 'Completed with group errors' in body
    fixed_id, state, body, directory = analyze(all_ids, [2, 3, 14], minimum=5)
    assert len(state['reports']) == 3 and not state['errors'], state
    for href in re.findall(r'class="jplag-report" href="([^"]+)"', body):
        with client.open(urllib.parse.urljoin(base, html.unescape(href)), timeout=30) as response:
            with zipfile.ZipFile(io.BytesIO(response.read())) as report:
                assert json.loads(report.read('topComparisons.json'))
    filter_id, state, body, directory = analyze(fixture['runs'], [3], extra={'filter_expr': 'uid > 0',
        'run_status': 0, 'first_run': fixture['runs'][1], 'last_run': fixture['runs'][2]})
    plan = json.loads((directory / 'plan.json').read_text())
    assert {run['run_id'] for group in plan['groups'] for run in group['runs']} == set(fixture['runs'][1:])
    invalid_id, state, body, _ = analyze(fixture['runs'], [3], expected='failed', extra={'filter_expr': 'status == ('})
    assert not state.get('reports') and state.get('message')
    text_id, state, body, directory = analyze(fixture['runs'] + cache['text'], [3, 14], minimum=5,
        extra={'parser_3': 'text', 'parser_14': 'text'})
    assert len(state['reports']) == 2
    plan = json.loads((directory / 'plan.json').read_text())
    assert {group['language'] for group in plan['groups']} == {'cpp', 'text'}
    assert {group['source_lang_id'] for group in plan['groups'] if group['language'] == 'text'} == {14}
    native_expression = f'id >= {fixture["runs"][1]} && id <= {fixture["runs"][2]} && status == OK'
    _, body = request({'SID': sid, 'action': 2, 'filter_expr': native_expression})
    transfer = next(form for form in re.findall(r'<form\b.*?</form>', body, re.S) if 'Antiplagiat: analyze displayed submissions' in form)
    mask = re.search(r'name="run_mask" value="([^"]*)"', transfer)[1]
    mask_size = re.search(r'name="run_mask_size" value="([^"]*)"', transfer)[1]
    _, body = request(query, {'SID': sid, 'action': query['action'], 'run_mask': mask, 'run_mask_size': mask_size})
    selected = html.unescape(re.search(r'name="run_ids"[^>]*value="([^"]*)"', body)[1])
    assert set(map(int, selected.split())) == set(fixture['runs'][1:]), selected
    assert html.escape(native_expression, quote=True) in body
    # Remove only our deliberate negative/auxiliary checks, preserving a real completed example.
    _, body = request(dict(query, job_id=short_id))
    delete_form = next(form for form in re.findall(r'<form method="post".*?</form>', body, re.S) if 'Delete this analysis and its files' in form)
    delete_action = re.search(r'name="action" value="(\d+)"', delete_form)[1]
    for job_id in created:
        if job_id != fixed_id:
            request(query, {'SID': sid, 'action': delete_action, 'job_id': job_id})
    cache['fixed_job'] = fixed_id
    cache_file.write_text(json.dumps(cache))
    print('PASS: real short-source failure diagnostics, partial reports, 5-token recovery, automatic C/C++/Perl parser selection, native expression/range/status filters and Main-page transfer')


if __name__ == '__main__':
    main()
