#!/usr/bin/env python3
# Copyright (C) 2026 Ejudge fork contributors.
# Modified by Artem Mirijanyan.
# Distributed under the GNU GPL, version 2 or any later version.

"""Application checks inside the disposable Ejudge web fixture; no sandbox probes."""

import html
import http.cookiejar
import json
import os
from pathlib import Path
import re
import time
import urllib.parse
import urllib.request


base = 'http://127.0.0.1'
actions = json.loads(os.environ['EJUDGE_JPLAG_ACTIONS'])
page_action, start_action, report_action, review_action, delete_action, main_action = actions
client = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))


def request(query, data=None):
    url = base + '/master?' + urllib.parse.urlencode(query)
    req = urllib.request.Request(url, data=urllib.parse.urlencode(data).encode() if data is not None else None)
    if data is not None:
        req.add_header('Origin', base)
    with client.open(req, timeout=15) as response:
        return response.geturl(), response.read().decode('utf-8')


url, text = request({'contest_id': 1}, {'contest_id': 1, 'login': 'ejudge', 'password': 'ejudge', 'role': 6, 'action': 2})
assert 'SID=' in url, 'Standard administrator login failed'
sid = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)['SID'][0]
assert 'Antiplagiat' in text, 'Jury menu link missing'
query = {'SID': sid, 'action': page_action}
_, text = request(query)
assert 'name="threshold"' in text and 'name="base_code"' in text, text[-1200:]
assert 'name="best_only"' in text and 'name="run_ids"' in text and 'name="include_hidden"' in text
assert 'Analysis history' in text and 'Similarity alone does not establish plagiarism' in text
assert '%>' not in text, 'CSP delimiter leaked into HTML'
problem = re.search(r'name="(problem_\d+)"', text)
language = re.search(r'name="(language_\d+)"', text)
assert problem and language
with urllib.request.urlopen(base + '/ejudge/jplag.js', timeout=10) as response:
    assert b'searchParams.set("file"' in response.read()
print('PASS: real JPlag jury page, original Ejudge header, selection controls, history and Viewer link script')

post = {'SID': sid, 'action': start_action, problem[1]: 1, language[1]: 1,
        'threshold': 70, 'best_only': 0, 'run_ids': '', 'include_hidden': 0}
_, text = request(query, dict(post, threshold=101))
assert 'job_id=' not in text, 'Invalid threshold unexpectedly created a job'
url, text = request(query, post)
job_id = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).get('job_id', [None])[0]
assert job_id and re.fullmatch('[0-7][0-9A-HJKMNP-TV-Z]{25}', job_id), url
for _ in range(60):
    _, text = request(dict(query, job_id=job_id))
    if 'No matching source submissions' in text:
        break
    time.sleep(0.1)
else:
    raise AssertionError('Empty-contest analysis did not reach its actual failed state')
assert job_id in text and 'failed' in text
assert 'Delete this analysis and its files' in text
print('PASS: POST starts a real background job; an empty selection reaches failed history without inventing a report')

_, text = request(query, {'SID': sid, 'action': review_action, 'job_id': job_id,
                         'first_run': 0, 'second_run': 1, 'reviewed': 1})
assert not list(Path('/home/judges').rglob('reviews.json')), 'Invalid pair unexpectedly saved a review'
state_files = list(Path('/home/judges').rglob('state.json'))
assert len(state_files) == 1
job_directory = state_files[0].parent
_, text = request(query, {'SID': sid, 'action': delete_action, 'job_id': job_id})
assert job_id not in text and 'Analysis history' in text, 'Deleted analysis remains in history'
assert not job_directory.exists(), 'Deleted analysis files remain on disk'
_, text = request({'SID': sid, 'action': main_action})
assert 'Antiplagiat' in text, 'Background job completion damaged the Ejudge event loop'
print('PASS: unavailable review is rejected, completed job files can be deleted, and the original main page stays usable')
