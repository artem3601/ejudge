#!/usr/bin/env python3
# Copyright (C) 2026 Ejudge fork contributors.
# Modified by Artem Mirijanyan.
# Distributed under the GNU GPL, version 2 or any later version.

"""Run client regressions in a disposable Chrome profile on an existing local stand."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', choices=['http://127.0.0.1:18090', 'http://localhost:18091'], required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--compare', action='store_true', help='Also use synthetic JPlag app submissions to check source comparison')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    env = dict(os.environ)
    if args.base == 'http://localhost:18091':
        env.setdefault('EJUDGE_TEST_MULTIPASS_GUI', '1')
        env.setdefault('EJUDGE_TEST_LOGIN', 'ejudge')
        env.setdefault('EJUDGE_TEST_PASSWORD', 'ejudge')
    if not env.get('EJUDGE_TEST_LOGIN') or not env.get('EJUDGE_TEST_PASSWORD'):
        parser.error('Set EJUDGE_TEST_LOGIN and EJUDGE_TEST_PASSWORD for the local fixture')
    if args.compare and args.base != 'http://localhost:18091':
        parser.error('Comparison fixtures belong only to localhost:18091')
    env.update(EJUDGE_TEST_CODE_EDITOR='1', EJUDGE_TEST_DRAFTS='1', EJUDGE_TEST_SHORTCUTS='1', EJUDGE_TEST_NOTIFICATIONS='1',
               EJUDGE_TEST_CUSTOM_INPUT='1',
               EJUDGE_TEST_SOURCE=str(root / 'ejudge/contest-1/problems/A/all_solutions/a_gcc.c'))
    output = args.output.resolve()
    chrome_path = env.get('EJUDGE_TEST_CHROME', '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome')
    with tempfile.TemporaryDirectory(prefix='ejudge-client-browser-') as name:
        profile = Path(name)
        chrome = subprocess.Popen([chrome_path, '--headless', '--disable-gpu', '--no-first-run',
                                   '--no-default-browser-check', '--user-data-dir=' + name,
                                   '--remote-debugging-port=0', 'about:blank'],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(100):
                if (profile / 'DevToolsActivePort').exists():
                    break
                if chrome.poll() is not None:
                    raise RuntimeError('Chrome exited before its test endpoint was ready')
                time.sleep(0.1)
            else:
                raise RuntimeError('Chrome test endpoint did not become ready')
            subprocess.run(['node', 'tests/ubuntu-baseline/capture.mjs', name, str(output), args.base],
                           cwd=root, env=env, check=True, timeout=240)
        finally:
            chrome.terminate()
            try:
                chrome.wait(timeout=10)
            except subprocess.TimeoutExpired:
                chrome.kill()
                chrome.wait()
    if args.compare:
        command = ['colima', 'ssh', '--profile', 'ejudge-jplag-app', '--', 'sudo', 'cat']
        fixture = json.loads(subprocess.check_output(command + ['/tmp/ejudge-jplag-fixture.json'], text=True, timeout=30))
        accounts = json.loads(subprocess.check_output(command + ['/tmp/ejudge-jplag-fixture-auth.json'], text=True, timeout=30))
        env.update(EJUDGE_TEST_LOGIN='jplag_one', EJUDGE_TEST_PASSWORD=accounts['jplag_one'])
        subprocess.run(['node', 'tests/client/compare_browser.mjs', args.base, str(output), *map(str, fixture['runs'])],
                       cwd=root, env=env, check=True, timeout=120)


if __name__ == '__main__':
    main()
