#!/usr/bin/env python3
# Copyright (C) 2026 Ejudge fork contributors.
# Modified by Artem Mirijanyan.
# Distributed under the GNU GPL, version 2 or any later version.

"""Submit genuine solutions and exercise JPlag through Ejudge on the native app stand."""

import html
import http.cookiejar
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
import io


def main():
    if os.geteuid() != 0 or socket.gethostname() != 'colima-ejudge-jplag-app':
        raise SystemExit('Run only in the dedicated JPlag application fixture')
    base = 'http://localhost:18091'
    client = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def request(query, data=None, template=None):
        url = base + '/new-master?' + urllib.parse.urlencode(query)
        content_type = 'application/x-www-form-urlencoded'
        body = urllib.parse.urlencode(data).encode() if data is not None else None
        if template is not None:
            boundary = 'ejudge-fixture-' + secrets.token_hex(16)
            parts = []
            for name, value in data.items():
                parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="base_code"; filename="template.cpp"\r\nContent-Type: text/plain\r\n\r\n'.encode())
            parts.append(template.encode())
            parts.append(f'\r\n--{boundary}--\r\n'.encode())
            body = b''.join(parts)
            content_type = 'multipart/form-data; boundary=' + boundary
        req = urllib.request.Request(url, data=body)
        if data is not None:
            req.add_header('Origin', base)
            req.add_header('Content-Type', content_type)
        with client.open(req, timeout=30) as response:
            return response.geturl(), response.read().decode('utf-8')

    auth_file = Path('/tmp/ejudge-jplag-fixture-auth.json')
    if auth_file.exists():
        accounts = json.loads(auth_file.read_text())
    else:
        accounts = {name: secrets.token_hex(16) for name in ('jplag_one', 'jplag_two')}
        auth_file.write_text(json.dumps(accounts))
        auth_file.chmod(0o600)
    for login, password in accounts.items():
        sql = f"INSERT INTO logins (login,password,neverclean) VALUES ('{login}','{password}',1) ON DUPLICATE KEY UPDATE neverclean=1;\n"
        sql += f"INSERT IGNORE INTO cntsregs (user_id,contest_id,status) SELECT user_id,1,0 FROM logins WHERE login='{login}';\n"
        subprocess.run(['mariadb', '-uroot', 'ejudge_app'], input=sql.encode(), check=True, capture_output=True)
    cli = '/opt/ejudge/bin/ejudge-contests-cmd'
    common = '''long common_template(long value) {
  long result = 0;
  for (long bit = 0; bit < 16; ++bit) {
    if (value & (1L << bit)) result += bit * bit;
    else result -= bit;
  }
  if (result > 100) return result / 2;
  if (result < -100) return -result;
  return result + value;
}
'''
    solution = common + '''#include <iostream>
int main() {
  long left, right;
  if (!(std::cin >> left >> right)) return 0;
  long result = left + right;
  if (left == 0) result = right;
  else if (right == 0) result = left;
  else {
    long values[2] = {left, right};
    for (int i = 0; i < 2; ++i) result += values[i];
    result -= left + right;
  }
  for (int i = 0; i < 3; ++i) { result += i; result -= i; }
  std::cout << result << '\\n';
  return 0;
}
'''
    with tempfile.TemporaryDirectory(prefix='ejudge-jplag-submit-') as temp:
        directory = Path(temp)
        def command(*args):
            return subprocess.check_output([cli, '1', *map(str, args)], text=True, timeout=30).strip()
        admin = directory / 'admin'
        password_file = directory / 'password'
        password_file.write_text('ejudge\n')
        password_file.chmod(0o600)
        command('master-login', '-f', admin, 'ejudge', password_file)
        # This is a persistent local fixture, not a five-hour real contest.
        login_url, _ = request({'contest_id': 1}, {'contest_id': 1, 'login': 'ejudge', 'password': 'ejudge',
                                                  'role': 6, 'action': 2, 'locale_id': 0})
        control_sid = urllib.parse.parse_qs(urllib.parse.urlsplit(login_url).query)['SID'][0]
        request({'SID': control_sid}, {'SID': control_sid, 'action': 'change-duration', 'dur': '0'})
        status = command('get-contest-status', admin)
        if status == 'not started':
            command('start-contest', admin)
        elif status != 'running':
            command('continue-contest', admin)
            assert command('get-contest-status', admin) == 'running'
        fixture_file = Path('/tmp/ejudge-jplag-fixture.json')
        runs = json.loads(fixture_file.read_text())['runs'] if fixture_file.exists() else []
        for index, login in enumerate(() if runs else ('jplag_one', 'jplag_one', 'jplag_two')):
            password_file.write_text(accounts[login] + '\n')
            team = directory / 'team'
            command('team-login', '-f', team, login, password_file)
            source = directory / 'solution.cpp'
            text = solution.replace('left', f'left_{index}').replace('right', f'right_{index}')
            if not index:
                text = text.replace('std::cout << result', 'std::cout << result + 1')
            source.write_text(text + '\n// fixture ' + secrets.token_hex(8) + '\n')
            run = int(command('team-submit-run', team, 'A', 'g++', source))
            runs.append(run)
        for _ in range(120):
            verdicts = [command('run-status', admin, run).split(';')[6] for run in runs]
            if verdicts[1:] == ['OK', 'OK'] and verdicts[0] not in ('CQ', 'CG', 'RU', 'PD'):
                break
            time.sleep(0.25)
        else:
            raise RuntimeError('Solutions did not finish normally: ' + repr(verdicts))
        previous = json.loads(fixture_file.read_text()) if fixture_file.exists() else {}
        extra_runs = previous.get('extra_runs', [])
        for index, login in enumerate(() if extra_runs else ('jplag_one', 'jplag_two')):
            password_file.write_text(accounts[login] + '\n')
            team = directory / 'team'
            command('team-login', '-f', team, login, password_file)
            source = directory / 'solution.c'
            source.write_text(common + '''#include <stdio.h>
int main(void) {
  long value, result = 0;
  while (scanf("%ld", &value) == 1) {
    if (value == 0) continue;
    result += value;
    for (int i = 0; i < 3; ++i) { result += i; result -= i; }
  }
  printf("%ld\\n", result);
  return 0;
}
''' + '// fixture ' + secrets.token_hex(8) + '\n')
            extra_runs.append(int(command('team-submit-run', team, 'B', 'gcc', source)))
        for _ in range(120):
            if all(command('run-status', admin, run).split(';')[6] == 'OK' for run in extra_runs):
                break
            time.sleep(0.25)
        else:
            raise RuntimeError('Additional C solutions did not receive OK')
        fixture_file.write_text(json.dumps(dict(previous, runs=runs, extra_runs=extra_runs)))
    print('PASS: genuine Ejudge submissions compiled and judged; two correct solutions and one incorrect solution')

    url, text = request({'contest_id': 1}, {'contest_id': 1, 'login': 'ejudge', 'password': 'ejudge', 'role': 6, 'action': 2, 'locale_id': 0})
    sid = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)['SID'][0]
    link = re.search(r'href="([^"]+)"[^>]*>\s*Antiplagiat\s*</a>', text)
    assert link, 'JPlag entry missing from jury menu'
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(html.unescape(link[1])).query))
    page_action = query['action']
    _, text = request(query)
    start_action = re.search(r'name="action" value="(\d+)"[^>]*>.*?name="problem_', text, re.S)
    # The first GET form is the standard contest switch; the POST form follows it.
    form = re.search(r'<form method="post".*?</form>', text, re.S)[0]
    start_action = re.search(r'name="action" value="(\d+)"', form)[1]
    problem = re.search(r'name="(problem_\d+)"', form)[1]
    labels = re.findall(r'<label><input[^>]+name="(language_\d+)"[^>]*>([^<]+)</label>', form)
    language = next(name for name, label in labels if 'C++' in html.unescape(label))
    query = {'SID': sid, 'action': page_action}

    def analyze(best_only, selected_runs, template=None, multiple=False):
        post = {'SID': sid, 'action': start_action, problem: 1, language: 1, 'threshold': 70,
                'best_only': best_only, 'run_ids': ' '.join(map(str, selected_runs))}
        if multiple:
            post.update({name: 1 for name in re.findall(r'name="(problem_\d+)"', form)})
            post.update({name: 1 for name, label in labels if 'GNU C ' in html.unescape(label)})
        url, _ = request(query, post, template)
        job_id = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)['job_id'][0]
        job_dir = Path('/home/judges/000001/var/jplag') / job_id
        for _ in range(300):
            request(dict(query, job_id=job_id))
            state = json.loads((job_dir / 'state.json').read_text())
            if state['state'] in ('finished', 'failed', 'interrupted'):
                break
            time.sleep(0.2)
        else:
            raise RuntimeError('Analysis did not complete')
        if state['state'] != 'finished':
            print('Analysis state:', state['state'], state.get('message'))
            for log in job_dir.glob('work_*/*.log'):
                print(log.name + ': ' + log.read_text(errors='replace')[-2500:])
            raise RuntimeError('Native JPlag web analysis failed')
        assert state['reports'] and len(state['reports']) == (2 if multiple else 1)
        _, body = request(dict(query, job_id=job_id))
        selected = set()
        for href in re.findall(r'class="jplag-report" href="([^"]+)"', body):
            report_link = urllib.parse.urljoin(base, html.unescape(href))
            with client.open(report_link + '&metadata=1', timeout=30) as response:
                assert response.headers.get_content_type() == 'application/json'
                metadata = json.load(response)
                assert metadata['contest_id'] == 1 and metadata['runs']
                assert all(item['login'] in accounts and item['language'] and item['status'] and item['source_url']
                           for item in metadata['runs'])
            with client.open(report_link, timeout=30) as response:
                data = response.read()
                assert response.headers['Content-Type'] == 'application/zip'
            with zipfile.ZipFile(io.BytesIO(data)) as report:
                mappings = json.loads(report.read('submissionMappings.json'))
                pairs = json.loads(report.read('topComparisons.json'))
                assert pairs, 'Genuine matching solutions absent from the report'
                selected.update(int(name.removeprefix('run_')) for name in mappings['submissionIds'])
                if template is not None:
                    matches = json.loads(report.read(f'basecode/run_{runs[1]:06d}.json'))
                    assert sum(item['tokens'] for item in matches) > 20
        assert not list(job_dir.glob('work_*/input')), 'Completed source snapshots were not cleaned'
        return job_id, selected, body

    all_id, selected, _ = analyze(0, runs)
    assert selected == set(runs), (selected, runs)
    best_id, selected, body = analyze(1, runs)
    assert selected == set(runs[1:]), (selected, runs)
    forms = re.findall(r'<form method="post".*?</form>', body, re.S)
    review_form = next(form for form in forms if 'name="first_run"' in form and 'name="second_run"' in form)
    review_action = re.search(r'name="action" value="(\d+)"', review_form)[1]
    _, body = request(query, {'SID': sid, 'action': review_action, 'job_id': best_id,
                             'first_run': runs[1], 'second_run': runs[2], 'reviewed': 1, 'comment': 'Fixture reviewed'})
    assert 'Fixture reviewed' in body
    _, body = request(query, {'SID': sid, 'action': review_action, 'job_id': best_id,
                             'first_run': runs[2], 'second_run': runs[1], 'reviewed': 0})
    assert 'Fixture reviewed' not in body
    _, body = request(query, {'SID': sid, 'action': review_action, 'job_id': all_id,
                             'first_run': runs[0], 'second_run': runs[1], 'reviewed': 1, 'comment': 'Own pair must be rejected'})
    assert 'Own pair must be rejected' not in body
    request(query, {'SID': sid, 'action': review_action, 'job_id': best_id,
                   'first_run': runs[1], 'second_run': runs[2], 'reviewed': 1, 'comment': 'Fixture reviewed'})
    template_id, selected, body = analyze(1, runs, common)
    assert selected == set(runs[1:])
    delete_form = next(form for form in re.findall(r'<form method="post".*?</form>', body, re.S)
                       if 'Delete this analysis and its files' in form)
    delete_action = re.search(r'name="action" value="(\d+)"', delete_form)[1]
    request(query, {'SID': sid, 'action': delete_action, 'job_id': template_id})
    assert not (Path('/home/judges/000001/var/jplag') / template_id).exists()
    multi_id, selected, _ = analyze(0, runs + extra_runs, multiple=True)
    assert selected == set(runs + extra_runs)
    fixture = {'all_job': all_id, 'best_job': best_id, 'multi_job': multi_id, 'runs': runs, 'extra_runs': extra_runs}
    Path('/tmp/ejudge-jplag-fixture.json').write_text(json.dumps(fixture))
    print('PASS: genuine JPlag web queue, all/best selection, multiple problems/languages, template exclusion, report, review/unmark and deletion')
    for locale, translated in ((1, 'Порог сходства'), (2, 'Поріг схожості'), (3, 'Ұқсастық шегі')):
        client = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        url, _ = request({'contest_id': 1}, {'contest_id': 1, 'login': 'ejudge', 'password': 'ejudge', 'role': 6,
                                           'action': 2, 'locale_id': locale})
        locale_sid = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)['SID'][0]
        _, body = request({'SID': locale_sid, 'action': page_action, 'job_id': best_id})
        assert translated in body, 'Missing translation for locale ' + str(locale)
    team_client = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    login_data = {'contest_id': 1, 'login': 'jplag_one', 'password': accounts['jplag_one'], 'action': 2, 'locale_id': 0}
    with team_client.open(base + '/new-client?contest_id=1', data=urllib.parse.urlencode(login_data).encode(), timeout=30) as response:
        team_url = response.geturl()
        assert b'Antiplagiat' not in response.read()
    team_sid = urllib.parse.parse_qs(urllib.parse.urlsplit(team_url).query)['SID'][0]
    report_url = next((Path('/home/judges/000001/var/jplag') / best_id).glob('work_*/report.jplag'))
    assert report_url.stat().st_size > 0
    # Reopen the ordinary administrator page to obtain its current report action.
    _, body = request({'SID': locale_sid, 'action': page_action, 'job_id': best_id})
    protected_url = urllib.parse.urljoin(base, html.unescape(re.search(r'class="jplag-report" href="([^"]+)"', body)[1]))
    protected_query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(protected_url).query))
    for opener, access_sid in ((team_client, team_sid), (urllib.request.build_opener(), None)):
        check_query = dict(protected_query)
        if access_sid:
            check_query['SID'] = access_sid
        else:
            check_query.pop('SID', None)
        with opener.open(base + '/new-master?' + urllib.parse.urlencode(check_query), timeout=30) as response:
            assert response.headers.get_content_type() != 'application/zip'
        check_query['metadata'] = 1
        with opener.open(base + '/new-master?' + urllib.parse.urlencode(check_query), timeout=30) as response:
            assert b'"runs"' not in response.read(), 'Submission identities exposed without jury rights'
            assert not response.read().startswith(b'PK'), 'Report unexpectedly available to an ordinary participant or guest'
    print('PASS: RU/UK/KK jury translations; ordinary participant and guest cannot open jury reports')


if __name__ == '__main__':
    main()
