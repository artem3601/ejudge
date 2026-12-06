#!/usr/bin/env python3
# Copyright (C) 2026 Ejudge fork contributors.
# Modified by Artem Mirijanyan.
# Distributed under the GNU GPL, version 2 or any later version.

"""Probe a genuine published multi-pass task without modifying the judge engine.

The original task is CC BY-SA, Yidi Zang / GCPC 2025, and stays outside Git.
Download problems.zip from https://2025.gcpc.nwerc.eu/materials and extract
jumbledpackets.zip to /tmp/ejudge-jumbledpackets.zip on the native app stand.
The installed contest is diagnostic: CF is expected, not a working integration.
"""

import hashlib
import json
import os
from pathlib import Path
import pwd
import resource
import shutil
import socket
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET
import zipfile


PACKAGE_SHA256 = 'b48f58b6783de4d2f3c2b17170d69bc2df3ba03bd47d970d1e5cd873bef9a503'
CONFIG = '''contest_id = 4
root_dir = "000004"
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
id = 3
short_name = "g++"
src_sfx = ".cpp"

[problem]
id = 1
short_name = "J"
long_name = "Jumbled Packets - multi-pass compatibility probe"
use_stdin = 1
use_stdout = 1
use_corr = 1
test_sfx = ".in"
corr_sfx = ".ans"
time_limit = 2
real_time_limit = 5
max_vm_size = 512M
max_file_size = 1M
check_cmd = "check"
checker_real_time_limit = 10
checker_max_vm_size = 512M
enable_text_form = 1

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

# Only adapt the argument/stream convention. Deliberately retain the official
# exit code and nextpass request instead of falsely accepting the first pass.
CHECKER = '''#!/usr/bin/python3
import pathlib, subprocess, sys, tempfile
validator = pathlib.Path(__file__).with_name('output-validator')
with tempfile.TemporaryDirectory(prefix='ejudge-gcpc-feedback-') as name:
    with open(sys.argv[2], 'rb') as answer:
        result = subprocess.run([str(validator), sys.argv[1], sys.argv[3], name,
                                 'case_sensitive'], stdin=answer, timeout=5)
    print('Official ICPC validator exit code:', result.returncode)
    nextpass = pathlib.Path(name, 'nextpass.in')
    if nextpass.exists():
        print('Official validator requested another solution invocation via nextpass.in:')
        print(nextpass.read_text()[:512])
    feedback = pathlib.Path(name, 'judgemessage.txt')
    if feedback.exists():
        print(feedback.read_text()[:1024])
    sys.exit(result.returncode)
'''

STATEMENT = '''<problem><statement language="en"><description>
<h3>Jumbled Packets - GCPC 2025, Yidi Zang</h3>
<p>Diagnostic import of a published multi-pass task, not a working multi-pass integration.</p>
<p>The original task asks the same program to encode a binary string, then decode
a rotated ternary string in a fresh execution. The original validator supplies
the following input through nextpass.in. This Ejudge configuration has no native
second-pass scheduler; the submitted official solution is expected to get CF.</p>
<p>The unchanged official statement, tests and jury sources are retained locally.
<a href="https://2025.gcpc.nwerc.eu/materials">Original statement and materials (CC BY-SA)</a>.</p>
</description></statement></problem>
'''


def main():
    if os.geteuid() != 0 or socket.gethostname() != 'colima-ejudge-jplag-app':
        raise SystemExit('Run only in the dedicated native application fixture')
    package = Path('/tmp/ejudge-jumbledpackets.zip')
    if not package.exists():
        package = Path('/home/judges/000004/source/jumbledpackets.zip')
    assert hashlib.sha256(package.read_bytes()).hexdigest() == PACKAGE_SHA256, 'Unexpected official archive'
    root = Path('/home/judges/000004')
    marker = root / '.run-twice-fixture'
    if root.exists() and not marker.exists():
        raise SystemExit('Contest 4 is occupied; refusing to overwrite it')
    definition = Path('/home/judges/data/contests/000004.xml')
    if definition.exists() and 'Run-twice compatibility probe' not in definition.read_text():
        raise SystemExit('Contest definition 4 is occupied')
    root.mkdir(exist_ok=True)
    marker.touch()
    for path in ('source', 'conf', 'var', 'problems/J/tests', 'problems/J/all_solutions', 'problems/J/attachments'):
        (root / path).mkdir(parents=True, exist_ok=True)
    source = root / 'source/gcpc2025-jumbledpackets'
    source.mkdir(exist_ok=True)
    with zipfile.ZipFile(package) as archive:
        for info in archive.infolist():
            path = Path(info.filename)
            assert not path.is_absolute() and '..' not in path.parts
            assert info.file_size < 2 * 1024 * 1024
        archive.extractall(source)
    if package != root / 'source/jumbledpackets.zip':
        shutil.copyfile(package, root / 'source/jumbledpackets.zip')
    problem = root / 'problems/J'
    validator_source = source / 'output_validators/output_validator/multipassInteractor.cpp'
    subprocess.run(['g++', '-std=c++20', '-O2', str(validator_source), '-o', str(problem / 'output-validator')],
                   check=True, capture_output=True, timeout=60)
    model = source / 'submissions/accepted/niko.cpp'
    summary = {'package_sha256': PACKAGE_SHA256, 'official_tests': [], 'reference_passes': 0}
    def validator_limits():
        # The supplied std::regex validator recursively matches 100k-byte
        # strings and exceeds the VM's default 8 MiB stack on GCC/arm64.
        # This is only the trusted reference validator, not a submission limit.
        resource.setrlimit(resource.RLIMIT_STACK, (128 * 1024 * 1024, 128 * 1024 * 1024))
    with tempfile.TemporaryDirectory(prefix='ejudge-runtwice-reference-') as name:
        work = Path(name)
        binary = work / 'official-solution'
        subprocess.run(['g++', '-std=c++17', '-O2', str(model), '-o', str(binary)],
                       check=True, capture_output=True, timeout=30)
        for test in sorted((source / 'data').rglob('*.in')):
            feedback = work / ('feedback-' + test.stem)
            feedback.mkdir()
            current = test.read_bytes()
            passes = 0
            for _ in range(11):
                result = subprocess.run([str(binary)], input=current, capture_output=True, timeout=3)
                assert result.returncode == 0, 'Official solution failed'
                current_file = work / 'current.in'
                current_file.write_bytes(current)
                following = feedback / 'nextpass.in'
                following.unlink(missing_ok=True)
                checked = subprocess.run([str(problem / 'output-validator'), str(current_file),
                                          str(test.with_suffix('.ans')), str(feedback), 'case_sensitive'],
                                         input=result.stdout, capture_output=True, timeout=5,
                                         preexec_fn=validator_limits)
                if checked.returncode != 42:
                    message = feedback / 'judgemessage.txt'
                    detail = message.read_text()[-1500:] if message.exists() else checked.stderr.decode()[-1500:]
                    raise RuntimeError(f'Official validation failed on {test.name}, pass {passes}: exit {checked.returncode}: {detail}')
                passes += 1
                if not following.exists():
                    break
                current = following.read_bytes()
            else:
                raise RuntimeError('Official validation_passes limit was exceeded')
            assert passes >= 2, 'The fixture must exercise actual distinct executions'
            summary['official_tests'].append({'test': str(test.relative_to(source)), 'passes': passes})
            summary['reference_passes'] += passes
        for test in sorted((source / 'attachments').glob('*.in')):
            result = subprocess.run(['python3', str(source / 'attachments/testing_tool.py'),
                                     '-f', str(test), str(binary)], capture_output=True, text=True, timeout=10)
            assert result.returncode == 0 and 'Ok, success.' in result.stdout, 'Official two-pass tool failed'
    print('PASS: unchanged official solution and validator:', len(summary['official_tests']),
          'tests,', summary['reference_passes'], 'fresh solution invocations; both official testing-tool examples passed')

    with tempfile.TemporaryDirectory(prefix='ejudge-runtwice-import-') as name:
        work = Path(name)
        output = work / 'problems'
        output.mkdir()
        packet = work / 'packet.cfg'
        import_package = work / 'original.zip'
        shutil.copyfile(package, import_package)
        packet.write_text('package_file = ' + json.dumps(str(import_package)) + '\nproblem_dir = '
                          + json.dumps(str(output)) + '\nproblem_xml_name = "problem.xml"\ntestset = "tests"\n')
        imported = subprocess.run(['/opt/ejudge/libexec/ejudge/bin/ej-polygon', str(packet)],
                                  cwd=work, capture_output=True, text=True, timeout=30)
        summary['original_import_exit'] = imported.returncode
        (root / 'var/original-import.log').write_text(imported.stdout + imported.stderr)
        summary['original_import_failed'] = ';FAILED;' in imported.stdout + imported.stderr
        assert summary['original_import_failed'], 'Unexpected importer response; investigate'
    print('CONFIRMED: the original ICPC multi-pass archive is rejected by the Polygon importer')

    for index, test in enumerate(sorted((source / 'data/sample').glob('*.in')), 1):
        shutil.copyfile(test, problem / f'tests/{index:03d}.in')
        shutil.copyfile(test.with_suffix('.ans'), problem / f'tests/{index:03d}.ans')
    shutil.copyfile(model, problem / 'all_solutions/niko.cpp')
    shutil.copyfile(source / 'problem_statement/problem.en.tex', problem / 'attachments/official-statement.tex')
    (problem / 'statement.xml').write_text(STATEMENT)
    (problem / 'check').write_text(CHECKER)
    (problem / 'check').chmod(0o755)
    (root / 'conf/serve.cfg').write_text(CONFIG)
    tree = ET.parse('/home/judges/data/contests/000001.xml')
    tree.getroot().set('id', '4')
    tree.getroot().find('root_dir').text = '000004'
    for tag in ('name', 'name_en'):
        tree.getroot().find(tag).text = 'Run-twice compatibility probe'
    tree.write(definition, encoding='utf-8', xml_declaration=True)
    owner = pwd.getpwnam('ejudge')
    for path in [root, *root.rglob('*'), definition]:
        os.chown(path, owner.pw_uid, owner.pw_gid)
    subprocess.run(['mariadb', '-uroot', 'ejudge_app'], input=(
        "INSERT IGNORE INTO cntsregs (user_id,contest_id,status) SELECT user_id,4,0 FROM logins "
        "WHERE login IN ('ejudge','jplag_one');\n").encode(), check=True, capture_output=True)
    # A new contest is read on demand. Do not restart the editor service or erase
    # any existing contest/session; all fixture paths are separate.
    with tempfile.TemporaryDirectory(prefix='ejudge-runtwice-session-') as name:
        work = Path(name)
        def command(*args):
            return subprocess.check_output(['/opt/ejudge/bin/ejudge-contests-cmd', '4', *map(str, args)],
                                           text=True, timeout=30).strip()
        password = work / 'password'
        password.write_text('ejudge\n')
        password.chmod(0o600)
        admin, team = work / 'admin', work / 'team'
        command('master-login', '-f', admin, 'ejudge', password)
        if command('get-contest-status', admin) == 'not started':
            command('start-contest', admin)
        accounts = json.loads(Path('/tmp/ejudge-jplag-fixture-auth.json').read_text())
        password.write_text(accounts['jplag_one'] + '\n')
        command('team-login', '-f', team, 'jplag_one', password)
        cache = root / 'var/run.json'
        if cache.exists():
            run = json.loads(cache.read_text())['run_id']
        else:
            run = int(command('team-submit-run', team, 'J', 'g++', model))
            cache.write_text(json.dumps({'run_id': run}))
        for _ in range(120):
            verdict = command('run-status', admin, run).split(';')[6]
            if verdict not in ('CQ', 'CG', 'RU', 'PD'):
                break
            time.sleep(.25)
        report = command('dump-report', admin, run)
        (root / 'var/diagnostic-report.txt').write_text(report)
        summary.update({'run_id': run, 'ejudge_verdict': verdict})
        assert verdict == 'CF', 'Unexpected diagnostic verdict; inspect the saved report'
        assert 'nextpass.in' in report, 'The official validator did not request the second invocation'
    (root / 'var/run-twice.json').write_text(json.dumps(summary, indent=2))
    print('CONFIRMED: Ejudge run', run, 'received CF; official validator requested nextpass.in, no second run was scheduled')
    print('Diagnostic fixture: http://localhost:18091/new-client?contest_id=4')


if __name__ == '__main__':
    main()
