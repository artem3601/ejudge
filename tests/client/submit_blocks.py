#!/usr/bin/env python3
# Copyright (C) 2026 Ejudge fork contributors.
# Modified by Artem Mirijanyan.
# Distributed under the GNU GPL, version 2 or any later version.

"""Finite per-user/per-problem submission-block storage and local HTTP regressions."""

import argparse
from html.parser import HTMLParser
import http.cookiejar
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request


class Page(HTMLParser):
    def __init__(self, source):
        super().__init__()
        self.forms, self.current = [], None
        self.feed(source)

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == 'form':
            self.current = {'action': attrs.get('action', ''), 'fields': {}}
            self.forms.append(self.current)
        elif tag == 'input' and self.current is not None and attrs.get('name'):
            self.current['fields'][attrs['name']] = attrs.get('value', '')

    def handle_endtag(self, tag):
        if tag == 'form':
            self.current = None


def storage(source):
    text = (source / 'lib/serve_2.c').read_text()
    start = text.index('int\nserve_user_submit_blocked(')
    body = text[start:text.index('int\nserve_team_name_setup_required(', start)]
    harness = r'''
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <dirent.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
struct global_data { unsigned char *var_dir; int contest_id; };
struct state { struct global_data *global; int contest_id; };
typedef struct state *serve_state_t;
''' + body + r'''
int main(int argc, char **argv) {
  assert(argc == 2);
  struct global_data global = { (unsigned char *) argv[1], 0 };
  struct state state = { &global, 1 }, reopened = { &global, 1 };
  unsigned char blocks[8];
  assert(serve_user_submit_blocked(&state, 12, 3) == 0);
  assert(serve_get_user_submit_blocks(&state, 12, blocks, 8) == 0 && !blocks[3]);
  assert(serve_set_user_submit_block(&state, 12, 3, 1) == 0);
  assert(serve_set_user_submit_block(&state, 12, 3, 1) == 0);
  assert(serve_user_submit_blocked(&reopened, 12, 3) == 1);
  assert(serve_user_submit_blocked(&state, 13, 3) == 0);
  assert(serve_user_submit_blocked(&state, 12, 4) == 0);
  assert(serve_get_user_submit_blocks(&state, 12, blocks, 8) == 0 && blocks[3] && !blocks[4]);
  state.contest_id = 2;
  assert(serve_user_submit_blocked(&state, 12, 3) == 0);
  state.contest_id = 1;
  assert(serve_set_user_submit_block(&state, 12, 3, 0) == 0);
  assert(serve_set_user_submit_block(&state, 12, 3, 0) == 0);
  assert(serve_user_submit_blocked(&state, 12, 3) == 0);
  assert(serve_set_user_submit_block(&state, 0, 3, 1) < 0);
  assert(serve_set_user_submit_block(&state, 12, -1, 1) < 0);
  assert(serve_set_user_submit_block(&state, 12, 3, 2) < 0);
  char path[PATH_MAX];
  snprintf(path, sizeof(path), "%s/submit-blocks/1/12", argv[1]);
  assert(rmdir(path) == 0);
  int fd = open(path, O_CREAT | O_WRONLY, 0600);
  assert(fd >= 0); close(fd);
  assert(serve_user_submit_blocked(&state, 12, 3) < 0);
  assert(serve_get_user_submit_blocks(&state, 12, blocks, 8) < 0);
  assert(serve_set_user_submit_block(&state, 12, 3, 1) < 0);
  return 0;
}
'''
    with tempfile.TemporaryDirectory(prefix='ejudge-submit-blocks-') as name:
        root = Path(name)
        (root / 'test.c').write_text(harness)
        subprocess.run(['cc', '-D_GNU_SOURCE', '-std=c17', '-Wall', '-Wextra', '-Werror',
                        '-Wno-sign-compare', '-Wno-pointer-sign', str(root / 'test.c'), '-o', str(root / 'test')], check=True, timeout=30)
        subprocess.run([str(root / 'test'), str(root)], check=True, timeout=10)
    print('PASS: actual storage functions isolate users/problems/contests, persist across reopen, unblock idempotently and report storage errors')


def web():
    if os.geteuid() != 0 or socket.gethostname() != 'colima-ejudge-jplag-app':
        raise SystemExit('HTTP tests run only in the dedicated native fixture')
    base = 'http://localhost:18091'
    # Existing synthetic administrator is also registered as a participant in contest 1.
    marker = Path('/home/judges/000001/var/submit-blocks/1/1/1')
    assert not marker.exists(), 'Preserved an existing submission block; select another fixture'
    proto = Path('/tmp/ejudge-submit-block-proto.h')
    header = proto.read_text()
    values, value = {}, -1
    enum = header[header.index('NEW_SRV_ACTION_LOGIN_PAGE'):]
    for name, assigned in re.findall(r'\b(NEW_SRV_ACTION_\w+)\s*(?:=\s*(\d+))?\s*,', enum):
        value = int(assigned) if assigned else value + 1
        values[name] = value

    def browser():
        return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def request(client, url, data=None, origin=base):
        req = urllib.request.Request(urllib.parse.urljoin(base, url),
                                     data=urllib.parse.urlencode(data).encode() if data is not None else None)
        if data is not None:
            req.add_header('Origin', origin)
        with client.open(req, timeout=30) as response:
            return response.geturl(), response.read().decode()

    def login(role):
        client = browser()
        endpoint = '/new-client' if role == 0 else '/new-judge' if role == 5 else '/new-master'
        url, page = request(client, endpoint + '?contest_id=1',
                            {'contest_id': 1, 'login': 'ejudge', 'password': 'ejudge',
                             'action': 2, 'locale_id': 0, 'role': role})
        sid = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)['SID'][0]
        return client, sid, endpoint

    def url(session, action, **extra):
        return session[2] + '?' + urllib.parse.urlencode({'SID': session[1], 'action': values[action], **extra})

    admin, team, judge = login(6), login(0), login(5)
    profile_url = url(admin, 'NEW_SRV_ACTION_VIEW_USER_INFO', user_id=1)
    _, profile = request(admin[0], profile_url)
    selected = next(form for form in Page(profile).forms
                    if form['fields'].get('prob_id') == '1' and 'blocked' in form['fields'])
    assert selected['fields']['blocked'] == '1' and 'Block submissions' in profile
    operation = urllib.parse.urljoin(profile_url, selected['action'])
    fields = selected['fields']
    try:
        _, denied = request(admin[0], operation + '?' + urllib.parse.urlencode(fields))
        assert not marker.exists(), 'GET changed a submission block'
        request(admin[0], operation, fields, origin='https://invalid.example')
        assert not marker.exists(), 'Cross-origin request changed a submission block'
        unauthorized = dict(fields, SID=team[1])
        request(team[0], '/new-client', unauthorized)
        assert not marker.exists(), 'Participant changed a submission block'
        request(judge[0], '/new-judge', dict(fields, SID=judge[1]))
        assert not marker.exists(), 'Judge role changed an administrator-only block'
        _, profile = request(admin[0], operation, fields)
        assert marker.exists() and 'Unblock submissions' in profile, 'GUI did not persist the block'
        unblock = next(form for form in Page(profile).forms
                       if form['fields'].get('prob_id') == '1' and 'blocked' in form['fields'])
        assert unblock['fields']['blocked'] == '0', 'Unblock form did not preserve the zero parameter'
        page_url = url(team, 'NEW_SRV_ACTION_VIEW_PROBLEM_SUBMIT', prob_id=1)
        _, page = request(team[0], page_url)
        assert 'Submissions for this problem are blocked.' in page
        assert not any('action_' + str(values['NEW_SRV_ACTION_SUBMIT_RUN']) in form['fields'] for form in Page(page).forms)
        own = next(form for form in re.findall(r'<form\b.*?</form>', page, re.S) if 'id="ej-run-input-form"' in form)
        assert 'name="lang_id"' in own and ('value="2"' in own or 'value="3"' in own), 'Own-test language selector disappeared'
        submit_url = url(team, 'NEW_SRV_ACTION_SUBMIT_RUN')
        data = {'prob_id': 1, 'lang_id': 2, 'text_form': '#include <stdio.h>\nint main(void){long a,b;if(scanf("%ld%ld",&a,&b)!=2)return 1;printf("%ld\\n",a+b);return 0;}\n'}
        _, denied = request(team[0], submit_url, data)
        assert 'Permission denied' in denied, 'Direct participant POST bypassed the block'
        with tempfile.TemporaryDirectory(prefix='ejudge-block-cli-') as name:
            root = Path(name)
            password = root / 'password'
            password.write_text('ejudge\n')
            password.chmod(0o600)
            session = root / 'session'
            source = root / 'source.c'
            source.write_text(data['text_form'])
            command = ['/opt/ejudge/bin/ejudge-contests-cmd', '1']
            result = subprocess.run(command + ['team-login', '-f', str(session), 'ejudge', str(password)],
                                    capture_output=True, text=True, timeout=30)
            assert result.returncode == 0, 'Fixture command login failed'
            result = subprocess.run(command + ['team-submit-run', str(session), 'A', 'gcc', str(source)],
                                    capture_output=True, text=True, timeout=30)
            assert result.returncode != 0 and 'denied' in (result.stdout + result.stderr).lower(), 'Command endpoint bypassed the block'
        _, response = request(team[0], url(team, 'NEW_SRV_ACTION_SUBMIT_RUN_INPUT'),
                              dict(data, text_form_input='17 25\n'))
        response = json.loads(response)
        assert response['ok'], 'Submission block also blocked running on own input'
        submit_id = response['result']['submit_id']
        for _ in range(100):
            _, result = request(team[0], url(team, 'NEW_SRV_ACTION_GET_SUBMIT', submit_id=submit_id))
            result = json.loads(result)['result']
            if result.get('output') is not None:
                break
            time.sleep(.1)
        assert result.get('output', '').strip() == '42' and result['status_str'] == 'OK', result
        # Another task still reaches its ordinary language validation.
        _, other = request(team[0], submit_url, dict(data, prob_id=2, lang_id=999999))
        assert 'Permission denied' not in other, 'Blocking A also blocked another task'
        reopened = login(0)
        _, page = request(reopened[0], url(reopened, 'NEW_SRV_ACTION_VIEW_PROBLEM_SUBMIT', prob_id=1))
        assert 'Submissions for this problem are blocked.' in page, 'Re-login bypassed the block'
        # Submit the real rendered Unblock form, without replacing its parameters.
        _, profile = request(admin[0], urllib.parse.urljoin(profile_url, unblock['action']), unblock['fields'])
        assert not marker.exists() and 'Block submissions' in profile, 'Rendered Unblock form failed'
    finally:
        if marker.exists():
            request(admin[0], operation, dict(fields, blocked=0))
    assert not marker.exists(), 'GUI unblock failed'
    _, page = request(team[0], url(team, 'NEW_SRV_ACTION_VIEW_PROBLEM_SUBMIT', prob_id=1))
    assert 'Submissions for this problem are blocked.' not in page
    assert any('action_' + str(values['NEW_SRV_ACTION_SUBMIT_RUN']) in form['fields'] for form in Page(page).forms)
    with tempfile.TemporaryDirectory(prefix='ejudge-block-unblocked-') as name:
        root = Path(name)
        password = root / 'password'
        password.write_text('ejudge\n')
        password.chmod(0o600)
        session, source = root / 'session', root / 'source.c'
        source.write_text(data['text_form'] + '// submission-block regression %d\n' % time.time_ns())
        command = ['/opt/ejudge/bin/ejudge-contests-cmd', '1']
        subprocess.run(command + ['team-login', '-f', str(session), 'ejudge', str(password)],
                       check=True, capture_output=True, timeout=30)
        submitted = subprocess.run(command + ['team-submit-run', str(session), 'A', 'gcc', str(source)],
                                   check=True, capture_output=True, text=True, timeout=30)
        run_id = int(submitted.stdout.strip())
        for _ in range(120):
            result = subprocess.run(command + ['team-run-status', str(session), str(run_id)],
                                    check=True, capture_output=True, text=True, timeout=30)
            status = result.stdout.strip().split(';')[6]
            if status not in ('CQ', 'CG', 'RU', 'PD'):
                break
            time.sleep(.1)
        assert status == 'OK', (run_id, status)
    print('PASS: GUI block/unblock, web/CLI denial, other-task access, re-login persistence, own test returns 42, unblocked submission reaches OK, and operation permission checks')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=Path('/src'))
    parser.add_argument('--web', action='store_true')
    args = parser.parse_args()
    web() if args.web else storage(args.source)


if __name__ == '__main__':
    main()
