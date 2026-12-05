#!/usr/bin/env python3
# Copyright (C) 2026 Ejudge fork contributors.
# Modified by Artem Mirijanyan.
# Distributed under the GNU GPL, version 2 or any later version.

"""Exercise upstream grader compilation through two genuine submission paths."""

import json
import os
from pathlib import Path
import pwd
import socket
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET


CONFIG = '''contest_id = 5
root_dir = "000005"
advanced_layout
contest_time = 0
score_system = "acm"
enable_continue
team_enable_src_view = 1
problem_navigation = 1
compile_dir = "/home/judges/compile/var/compile"
sleep_time = 1000
cr_serialization_key = 22726
enable_language_import

[language]
id = 77
short_name = "custom"
src_sfx = ".cpp"
enable_custom = 1
enabled = 1
'''


def main():
    if os.geteuid() != 0 or socket.gethostname() != 'colima-ejudge-jplag-app':
        raise SystemExit('Run only in the dedicated native application fixture')
    root = Path('/home/judges/000005')
    marker = root / '.grader-fixture'
    definition = Path('/home/judges/data/contests/000005.xml')
    if root.exists() and not marker.exists():
        raise SystemExit('Contest 5 is occupied')
    if definition.exists() and 'Grader fixture' not in definition.read_text():
        raise SystemExit('Contest definition 5 is occupied')
    root.mkdir(exist_ok=True)
    marker.touch()
    (root / 'conf').mkdir(exist_ok=True)
    (root / 'var').mkdir(exist_ok=True)
    header = '#include <iostream>\nlong long sum(long long, long long);\n'
    grader = 'int main() { long long a, b; std::cin >> a >> b; std::cout << sum(a, b) << "\\n"; }\n'
    config = CONFIG
    for number, name in enumerate(('H', 'L'), 1):
        problem = root / 'problems' / name
        tests = problem / 'tests'
        tests.mkdir(parents=True, exist_ok=True)
        for index, (data, answer) in enumerate((('17 25\n', '42\n'), ('-12 7\n', '-5\n')), 1):
            (tests / ('%03d.in' % index)).write_text(data)
            (tests / ('%03d.ans' % index)).write_text(answer)
        statement = ('<problem><statement language="en"><description><p>Implement '
                     '<code>long long sum(long long a, long long b)</code>. Return a+b. '
                     'Do not provide main; the grader handles input and output.</p>'
                     '</description></statement></problem>')
        (problem / 'statement.xml').write_text(statement)
        config += '''
[problem]
id = %d
short_name = "%s"
long_name = "Grader: %s"
use_stdin = 1
use_stdout = 1
use_corr = 1
test_sfx = ".in"
corr_sfx = ".ans"
time_limit = 2
real_time_limit = 5
max_vm_size = 512M
standard_checker = "cmp_int"
enable_text_form = 1
custom_lang_name = "C++17 (grader)"
''' % (number, name, 'header/footer' if name == 'H' else 'separate compilation')
        if name == 'H':
            (problem / 'grader-header.cpp').write_text(header)
            (problem / 'grader-footer.cpp').write_text(grader)
            config += 'source_header = "grader-header.cpp"\nsource_footer = "grader-footer.cpp"\n'
            command = problem / 'compile-grader'
            command.write_text('#!/bin/sh\nset -eu\nexec /usr/bin/g++ -std=c++17 -O2 -x c++ "$1" -o "$2"\n')
            command.chmod(0o755)
            config += 'custom_compile_cmd = "compile-grader"\n'
        else:
            sources = problem / 'grader'
            sources.mkdir(exist_ok=True)
            (sources / 'grader.hpp').write_text(header)
            (sources / 'grader.cpp').write_text('#include "grader.hpp"\n' + grader)
            command = problem / 'compile-grader'
            command.write_text('#!/bin/sh\nset -eu\nexec /usr/bin/g++ -std=c++17 -O2 -I. -x c++ "$1" grader.cpp -o "$2"\n')
            command.chmod(0o755)
            config += 'custom_compile_cmd = "compile-grader"\nextra_src_dir = "%s"\n' % sources
    config += '''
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
    (root / 'conf/serve.cfg').write_text(config)
    tree = ET.parse('/home/judges/data/contests/000004.xml')
    tree.getroot().set('id', '5')
    tree.getroot().find('root_dir').text = '000005'
    for tag in ('name', 'name_en'):
        tree.getroot().find(tag).text = 'Grader fixture'
    tree.write(definition, encoding='utf-8', xml_declaration=True)
    owner = pwd.getpwnam('ejudge')
    for path in [root, *root.rglob('*'), definition]:
        os.chown(path, owner.pw_uid, owner.pw_gid)
    subprocess.run(['mariadb', '-uroot', 'ejudge_app'], input=(
        "INSERT IGNORE INTO cntsregs (user_id,contest_id,status) "
        "SELECT user_id,5,0 FROM logins WHERE login IN ('ejudge','jplag_one','jplag_two');\n").encode(), check=True, capture_output=True)
    with tempfile.TemporaryDirectory(prefix='ejudge-grader-check-') as name:
        work = Path(name)
        password = work / 'password'
        password.write_text('ejudge\n')
        password.chmod(0o600)
        admin, team = work / 'admin', work / 'team'

        def command(*args):
            return subprocess.check_output(['/opt/ejudge/bin/ejudge-contests-cmd', '5', *map(str, args)],
                                           text=True, timeout=30).strip()

        command('master-login', '-f', admin, 'ejudge', password)
        if command('get-contest-status', admin) == 'not started':
            command('start-contest', admin)
        command('team-login', '-f', team, 'ejudge', password)
        results = []
        for problem in ('H', 'L'):
            for expected, source in [('OK', 'long long sum(long long a, long long b) { return a+b; }'),
                                     ('WA', 'long long sum(long long a, long long b) { return a-b; }'),
                                     ('CE', 'long long wrong_function(long long a, long long b) { return a+b; }')]:
                path = work / 'solution.cpp'
                path.write_text(source + '\n// grader regression %d\n' % time.time_ns())
                run = int(command('team-submit-run', team, problem, 'custom', path))
                for _ in range(240):
                    status = command('run-status', admin, run).split(';')[6]
                    if status not in ('CQ', 'CG', 'RU', 'PD'):
                        break
                    time.sleep(.25)
                report = command('dump-report', admin, run)
                (root / ('var/run-%d.xml' % run)).write_text(report)
                assert status == expected, (problem, expected, status, report[:2000])
                results.append({'problem': problem, 'run_id': run, 'status': status})
                print('PASS:', problem, run, status, flush=True)
        (root / 'var/grader-results.json').write_text(json.dumps(results, indent=2))


if __name__ == '__main__':
    main()
