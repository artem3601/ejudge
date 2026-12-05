#!/usr/bin/env python3
# Copyright (C) 2026 Ejudge fork contributors.
# Modified by Artem Mirijanyan.
# Distributed under the GNU GPL, version 2 or any later version.

"""Run the finite statement/MathJax/clipboard regression on the local app stand."""

import argparse
import json
import os
from pathlib import Path
import subprocess


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prepare', action='store_true')
    parser.add_argument('--output', type=Path, default=Path('/private/tmp/ejudge-statement-review'))
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    output = args.output.resolve()
    if output == root or root in output.parents:
        parser.error('Keep browser artifacts outside the repository')
    ssh = ['colima', 'ssh', '--profile', 'ejudge-jplag-app', '--', 'sudo']
    if args.prepare:
        subprocess.run(ssh + ['python3', '-'], input=Path(__file__).with_name('statement_fixture.py').read_bytes(), check=True)
    accounts = json.loads(subprocess.check_output(ssh + ['cat', '/tmp/ejudge-jplag-fixture-auth.json']))
    env = dict(os.environ, EJUDGE_STATEMENT_PASSWORD=accounts['jplag_one'])
    subprocess.run(['node', str(Path(__file__).with_name('statement_browser.mjs')),
                    'http://localhost:18091', str(output)], env=env, check=True, timeout=180)


if __name__ == '__main__':
    main()
