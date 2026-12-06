#!/usr/bin/env python3
# Copyright (C) 2026 Ejudge fork contributors.
# Modified by Artem Mirijanyan.
# Distributed under the GNU GPL, version 2 or any later version.

"""Rejudge the marked GCPC fixture under each native scoring system."""

import json
import os
from pathlib import Path
import re
import socket
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET


def main():
    if os.geteuid() != 0 or socket.gethostname() != 'colima-ejudge-jplag-app':
        raise SystemExit('Run only in the dedicated native application fixture')
    root = Path('/home/judges/000004')
    if not (root / '.run-twice-fixture').exists():
        raise SystemExit('Prepare the genuine GCPC fixture first')
    config = root / 'conf/serve.cfg'
    original = config.read_bytes()
    assert 'checker_protocol = "multipass"' in original.decode()
    results = {}
    with tempfile.TemporaryDirectory(prefix='ejudge-multipass-scoring-') as name:
        work = Path(name)
        session, password = work / 'session', work / 'password'
        password.write_text('ejudge\n')
        password.chmod(0o600)

        def command(*args):
            return subprocess.check_output(
                ['/opt/ejudge/bin/ejudge-contests-cmd', '4', *map(str, args)],
                text=True, timeout=30).strip()

        def reload_config():
            # The CLI unload is deferred by up to 60 seconds. Restart only
            # the fixture web daemon; keep the editor and workers running.
            old_pids = []
            for proc in Path('/proc').iterdir():
                if not proc.name.isdigit():
                    continue
                try:
                    if (proc / 'exe').resolve().name == 'ej-contests':
                        old_pids.append(proc)
                except OSError:
                    pass
            subprocess.run(['/opt/ejudge/libexec/ejudge/bin/ej-contests-control', 'stop'],
                           check=True, capture_output=True, timeout=30)
            for attempt in range(150):
                if not any(proc.exists() for proc in old_pids):
                    break
                time.sleep(.1)
            assert not any(proc.exists() for proc in old_pids), 'Old web daemon did not stop'
            subprocess.run(['/opt/ejudge/bin/ejudge-control', '-nu', '-ns', '-no', '-nr',
                            '-nj', '-u', 'ejudge', '-g', 'ejudge', 'start'],
                           check=True, capture_output=True, timeout=30)

        command('master-login', '-f', session, 'ejudge', password)
        team = work / 'team'
        accounts = json.loads(Path('/tmp/ejudge-jplag-fixture-auth.json').read_text())
        password.write_text(accounts['jplag_one'] + '\n')
        command('team-login', '-f', team, 'jplag_one', password)
        model = (root / 'source/gcpc2025-jumbledpackets/submissions/accepted/niko.cpp').read_bytes()
        try:
            for scoring in ('acm', 'kirov', 'olympiad', 'moscow'):
                text = re.sub(r'score_system\s*=\s*"[^"]+"',
                              'score_system = "' + scoring + '"', original.decode(), count=1)
                config.write_text(text)
                reload_config()
                assert command('get-contest-type', session) == scoring, 'Configuration did not reload'
                if scoring == 'olympiad':
                    command('set-judging-mode', session)
                submission = work / 'solution.cpp'
                submission.write_bytes(model + ('\n// scoring regression: ' + scoring + ' ' + str(time.time_ns()) + '\n').encode())
                run_id = int(command('team-submit-run', team, 'J', 'g++', submission))
                for attempt in range(240):
                    status = command('run-status', session, run_id).split(';')[6]
                    if status not in ('CQ', 'CG', 'RU', 'PD'):
                        candidate = command('dump-report', session, run_id)
                        parsed = ET.fromstring(candidate[candidate.index('<?xml'):])
                        if parsed.get('scoring') == scoring.upper():
                            break
                    time.sleep(.25)
                report = command('dump-report', session, run_id)
                (root / ('var/multipass-' + scoring + '.xml')).write_text(report)
                assert status == 'OK', (scoring, status)
                parsed = ET.fromstring(report[report.index('<?xml'):])
                assert parsed.get('scoring') == scoring.upper(), parsed.attrib
                tests = parsed.findall('./tests/test')
                assert len(tests) == 2, (scoring, len(tests))
                for test in tests:
                    assert test.get('status') == 'OK'
                    log = test.findtext('checker', '')
                    assert 'Pass 1: OK' in log and 'Pass 2: OK' in log, log
                results[scoring] = {
                    'status': status, 'run_id': run_id, 'tests': len(tests), 'score': parsed.get('score'),
                    'passes_verified': True,
                }
                print('PASS:', scoring, results[scoring], flush=True)
        finally:
            config.write_bytes(original)
            reload_config()
    (root / 'var/multipass-scoring.json').write_text(json.dumps(results, indent=2))


if __name__ == '__main__':
    main()
