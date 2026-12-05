#!/usr/bin/env python3
# Copyright (C) 2026 Ejudge fork contributors.
# Modified by Artem Mirijanyan.
# Distributed under the GNU GPL, version 2 or any later version.

"""Exercise existing interactive/output-only/group-merge modes in a separate test contest."""

import http.cookiejar
import json
import os
from pathlib import Path
import pwd
import re
import secrets
import socket
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request
import urllib.error
import xml.etree.ElementTree as ET


CONFIG = '''contest_id = 2
root_dir = "000002"
advanced_layout
contest_time = 300
score_system = "kirov"
enable_continue
team_enable_src_view = 1
compile_dir = "/home/judges/compile/var/compile"
sleep_time = 1000
cr_serialization_key = 22724
enable_language_import

[language]
id = 2
short_name = "gcc"
src_sfx = ".c"

[problem]
short_name = Generic
abstract
use_stdin = 1
use_stdout = 1
use_corr = 1
test_sfx = ".dat"
corr_sfx = ".ans"
real_time_limit = 5
time_limit = 1
max_vm_size = 128M
max_file_size = 1M
standard_checker = "cmp_int"

[problem]
id = 1
short_name = "I"
long_name = "Interactive compatibility fixture"
super = Generic
interactor_cmd = "interact"
standard_checker = "cmp_int"
full_score = 100

[problem]
id = 2
short_name = "O"
long_name = "Output-only compatibility fixture"
super = Generic
type = "output-only"
standard_checker = "cmp_int"
full_score = 100

[problem]
id = 3
short_name = "G"
long_name = "Group-merge compatibility fixture"
super = Generic
standard_valuer = "gvaluer"
standard_checker = "cmp_int"
interactive_valuer = 1
enable_group_merge = 1
full_score = 100

[tester]
name = Generic
abstract
no_core_dump
kill_signal = KILL
memory_limit_type = "default"
secure_exec_type = "static"
clear_env

[tester]
any
super = Generic
'''
INTERACTOR = '''#include <stdio.h>
int main(int argc, char **argv)
{
  long left, right, answer;
  if (argc < 3) return 6;
  FILE *input = fopen(argv[1], "r");
  if (!input || fscanf(input, "%ld%ld", &left, &right) != 2) return 6;
  fclose(input);
  printf("%ld %ld\\n", left, right);
  fflush(stdout);
  if (scanf("%ld", &answer) != 1) return 5;
  FILE *output = fopen(argv[2], "w");
  if (!output) return 6;
  fprintf(output, "%ld\\n", answer);
  fclose(output);
  return answer == left + right ? 0 : 5;
}
'''
SOLUTION = '''#include <stdio.h>
int main(void) {
  long left, right;
  if (scanf("%ld%ld", &left, &right) != 2) return 1;
  printf("%ld\\n", left + right);
  fflush(stdout);
  return 0;
}
'''
GROUP_SOLUTION = '''#include <stdio.h>
int main(void) {
  int value;
  if (scanf("%d", &value) != 1) return 1;
  printf("%d\\n", value == WHICH ? value : 0);
  return 0;
}
'''


def main():
    if os.geteuid() != 0 or socket.gethostname() != 'colima-ejudge-jplag-app':
        raise SystemExit('Run only in the dedicated local application fixture')
    root = Path('/home/judges/000002')
    marker = root / '.compatibility-fixture'
    if root.exists() and not marker.exists():
        raise SystemExit('Contest 2 is not our fixture; refusing to change it')
    root.mkdir(exist_ok=True)
    marker.write_text('Interactive, output-only and group-merge fixture\n')
    for path in ('conf', 'var', 'problems/I/tests', 'problems/O/tests', 'problems/G/tests'):
        (root / path).mkdir(parents=True, exist_ok=True)
    config_path = root / 'conf/serve.cfg'
    config_changed = not config_path.exists() or config_path.read_text() != CONFIG
    config_path.write_text(CONFIG)
    for problem, inputs, answers in (('I', ['1 2\n', '17 25\n'], ['3\n', '42\n']),
                                     ('O', ['unused\n'], ['3\n']), ('G', ['1\n', '2\n'], ['1\n', '2\n'])):
        for index, (data, answer) in enumerate(zip(inputs, answers), 1):
            (root / f'problems/{problem}/tests/{index:03d}.dat').write_text(data)
            (root / f'problems/{problem}/tests/{index:03d}.ans').write_text(answer)
    (root / 'problems/I/interact.c').write_text(INTERACTOR)
    subprocess.run(['cc', '-std=c17', '-Wall', '-Wextra', '-Werror', str(root / 'problems/I/interact.c'),
                    '-o', str(root / 'problems/I/interact')], check=True, capture_output=True, timeout=30)
    (root / 'problems/G/valuer.cfg').write_text('group base { tests 1; score 30; }\ngroup extra { tests 2; score 70; }\n')
    owner = pwd.getpwnam('ejudge')
    for path in [root, *root.rglob('*')]:
        os.chown(path, owner.pw_uid, owner.pw_gid)
    tree = ET.parse('/home/judges/data/contests/000001.xml')
    tree.getroot().set('id', '2')
    for name in ('name', 'name_en'):
        tree.getroot().find(name).text = 'Compatibility fixture'
    tree.getroot().find('root_dir').text = '000002'
    contest = Path('/home/judges/data/contests/000002.xml')
    if contest.exists() and 'Compatibility fixture' not in contest.read_text():
        raise SystemExit('Contest definition 2 belongs to another test; refusing to overwrite it')
    tree.write(contest, encoding='utf-8', xml_declaration=True)
    os.chown(contest, owner.pw_uid, owner.pw_gid)
    accounts = json.loads(Path('/tmp/ejudge-jplag-fixture-auth.json').read_text())
    subprocess.run(['mariadb', '-uroot', 'ejudge_app'],
                    input=b"INSERT IGNORE INTO cntsregs (user_id,contest_id,status) SELECT user_id,2,0 FROM logins WHERE login='jplag_one';\n",
                    check=True, capture_output=True)
    if config_changed:
        subprocess.run(['/opt/ejudge/bin/ejudge-control', 'stop'], check=True, capture_output=True)
        subprocess.run(['/opt/ejudge/bin/ejudge-control', '-u', 'ejudge', '-g', 'ejudge', 'start'], check=True, capture_output=True)
    cli = '/opt/ejudge/bin/ejudge-contests-cmd'
    with tempfile.TemporaryDirectory(prefix='ejudge-compat-session-') as name:
        work = Path(name)
        def command(*args):
            return subprocess.check_output([cli, '2', *map(str, args)], text=True, timeout=30).strip()
        password = work / 'password'
        password.write_text('ejudge\n')
        password.chmod(0o600)
        admin, team = work / 'admin', work / 'team'
        command('master-login', '-f', admin, 'ejudge', password)
        status = command('get-contest-status', admin)
        if status == 'not started':
            command('start-contest', admin)
        elif status != 'running':
            raise RuntimeError('Fixture contest must be running')
        password.write_text(accounts['jplag_one'] + '\n')
        command('team-login', '-f', team, 'jplag_one', password)
        records_file = root / 'var/compatibility.json'
        records = json.loads(records_file.read_text()) if records_file.exists() else {}
        cases = [('interactive_ok', 'I', 'gcc', SOLUTION, ('OK',)),
                 ('interactive_wrong', 'I', 'gcc', SOLUTION.replace('left + right', 'left + right + 1'), ('PT', 'WA')),
                 ('output_ok', 'O', '0', '3\n', ('OK',)), ('output_wrong', 'O', '0', '0\n', ('PT', 'WA')),
                 ('group_base', 'G', 'gcc', GROUP_SOLUTION.replace('WHICH', '1'), ('PT',)),
                 ('group_extra', 'G', 'gcc', GROUP_SOLUTION.replace('WHICH', '2'), ('PT',))]
        for key, problem, language, source, expected in cases:
            if key not in records:
                path = work / ('source.c' if language != '0' else 'answer.txt')
                if language != '0':
                    source += '\n// fixture ' + secrets.token_hex(8) + '\n'
                path.write_text(source)
                records[key] = int(command('team-submit-run', team, problem, language, path))
                records_file.write_text(json.dumps(records))
            run = records[key]
            for _ in range(120):
                verdict = command('run-status', admin, run).split(';')[6]
                if verdict not in ('CQ', 'CG', 'RU', 'PD'):
                    break
                time.sleep(0.25)
            if verdict not in expected:
                report = command('dump-report', admin, run)
                xml = ET.fromstring(report[report.index('<?xml'):])
                detail = xml.findtext('comment', '')
                raise RuntimeError(f'{key}: expected {expected}, received {verdict} (run {run}): {detail}')
            if key.startswith('group_'):
                report = command('dump-report', admin, run)
                header = ET.fromstring(re.search(r'<testing-report\b[^>]*>', report)[0][:-1] + '/>')
                assert int(header.attrib['score']) == (30 if key == 'group_base' else 70), header.attrib
            print('PASS:', key, verdict)
    client = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    data = urllib.parse.urlencode({'contest_id': 2, 'login': 'jplag_one', 'password': accounts['jplag_one'], 'action': 2, 'locale_id': 0}).encode()
    with client.open('http://localhost:18091/new-client?contest_id=2', data=data, timeout=30) as response:
        sid = urllib.parse.parse_qs(urllib.parse.urlsplit(response.geturl()).query)['SID'][0]
    query = urllib.parse.urlencode({'SID': sid, 'action': 'problem-status-json', 'problem': 3, 'json': 1})
    try:
        with client.open('http://localhost:18091/new-client?' + query, timeout=30) as response:
            status = json.load(response)
    except urllib.error.HTTPError as error:
        content = error.read()
        try:
            detail = json.loads(content).get('error')
        except ValueError:
            detail = 'HTTP ' + str(error.code)
        raise RuntimeError('Problem-summary API rejected fixture request: ' + str(detail)) from None
    assert status['ok'], status
    result = status['result']
    assert result['problem']['run_penalty'] == 1, result
    assert result['problem_status']['best_score'] == 99, result
    print('PASS: two partial submissions merge into 100 raw points; existing Kirov attempt penalty preserves the displayed score of 99')


if __name__ == '__main__':
    main()
