#!/usr/bin/env python3
# Copyright (C) 2026 Ejudge fork contributors.
# Modified by Artem Mirijanyan.
# Distributed under the GNU GPL, version 2 or any later version.

"""Check notification metadata using ordinary messages in the local app fixture."""

import http.cookiejar
import json
import os
from pathlib import Path
import re
import socket
import urllib.parse
import urllib.request


if os.geteuid() != 0 or socket.gethostname() != 'colima-ejudge-jplag-app':
    raise SystemExit('Run only in the dedicated local application fixture')
base = 'http://localhost:18091'
accounts = json.loads(Path('/tmp/ejudge-jplag-fixture-auth.json').read_text())


def browser():
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))


def request(client, endpoint, query, data=None):
    req = urllib.request.Request(base + endpoint + '?' + urllib.parse.urlencode(query),
                                 data=urllib.parse.urlencode(data).encode() if data is not None else None)
    if data is not None:
        req.add_header('Origin', base)
    with client.open(req, timeout=30) as response:
        return response.geturl(), response.read().decode()


admin, team = browser(), browser()
url, main = request(admin, '/new-master', {'contest_id': 1},
                    {'contest_id': 1, 'login': 'ejudge', 'password': 'ejudge', 'role': 6, 'action': 2, 'locale_id': 0})
admin_sid = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)['SID'][0]
url, page = request(team, '/new-client', {'contest_id': 1},
                    {'contest_id': 1, 'login': 'jplag_one', 'password': accounts['jplag_one'], 'action': 2, 'locale_id': 0})
sid = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)['SID'][0]
action = re.search(r'var NEW_SRV_ACTION_JSON_USER_STATE=(\d+)', page)[1]
query = {'SID': sid, 'action': action}
_, plain = request(team, '/new-client', query)
assert 'notifications' not in json.loads(plain), 'Original state API unexpectedly changed'
_, text = request(team, '/new-client', dict(query, notify=1, clar_cursor=-1))
state = json.loads(text)['notifications']
assert state['messages'] == state['announcements'] == 0
form = next(form for form in re.findall(r'<form\b.*?</form>', main, re.S) if 'name="msg_text"' in form)
submit = re.search(r'name="action_(\d+)"', form)
if not submit:
    submit = re.search(r'name="action" value="(\d+)"', form)
assert submit, 'Existing jury message action was not found'
for destination in ('jplag_one', 'jplag_two', 'all'):
    _, text = request(admin, '/new-master', {'SID': admin_sid},
                      {'SID': admin_sid, 'action': submit[1], 'msg_dest_login': destination,
                       'msg_subj': 'Synthetic notification fixture', 'msg_text': 'Synthetic message body, never included in notifications'})
    assert 'Error:' not in re.search(r'<title>(.*?)</title>', text, re.S)[1]
_, text = request(team, '/new-client', dict(query, notify=1, clar_cursor=state['cursor']))
next_state = json.loads(text)['notifications']
assert next_state['messages'] == 1 and next_state['announcements'] == 1, next_state
assert 'Synthetic message body' not in text
_, text = request(team, '/new-client', dict(query, notify=1, clar_cursor=next_state['cursor']))
assert json.loads(text)['notifications'] == dict(cursor=next_state['cursor'], messages=0, announcements=0)
print('PASS: actual jury reply/announcement metadata, recipient filtering, unchanged original API and no repeated events')
