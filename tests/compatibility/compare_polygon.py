#!/usr/bin/env python3
# Copyright (C) 2026 Ejudge fork contributors.
# Modified by Artem Mirijanyan.
# Distributed under the GNU GPL, version 2 or any later version.

"""Compare a local Polygon fixture against the pinned upstream image and native fork."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import uuid


REVISION = '6301d96a679d257d59ef71293707014da01bc32d'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--upstream-tree', type=Path, required=True)
    parser.add_argument('--image', default='ejudge-local-ubuntu:6301d96-arm64')
    parser.add_argument('--profile', default='ejudge-jplag-app')
    args = parser.parse_args()
    for file in ('bin/ej-polygon.c', 'lib/polygon_xml.c', 'lib/polygon_packet.c'):
        original = subprocess.check_output(['git', '-C', str(args.upstream_tree), 'show', REVISION + ':' + file], timeout=10)
        digest = hashlib.sha256(original).hexdigest()
        actual = subprocess.check_output(['docker', 'run', '--rm', '--pull', 'never', '--network', 'none',
                                          args.image, 'sha256sum', '/src/' + file], text=True, timeout=30).split()[0]
        assert actual == digest, 'Baseline importer source does not match pinned upstream'
    script = Path(__file__).with_name('polygon.py').read_bytes()
    name = 'ejudge-polygon-compat-' + uuid.uuid4().hex[:8]
    try:
        original = subprocess.run(['docker', 'run', '--rm', '--pull', 'never', '--name', name, '--label', 'project=ejudge-01a22810',
                                   '--network', 'none', '--cpus', '1', '--memory', '256m', '--pids-limit', '64', '-i', args.image,
                                   'python3', '-', '--manifest'], input=script, capture_output=True, check=True, timeout=75)
        modified = subprocess.run(['colima', 'ssh', '--profile', args.profile, '--', 'python3', '-', '--manifest'],
                                  input=script, capture_output=True, check=True, timeout=75)
        assert json.loads(original.stdout) == json.loads(modified.stdout), 'Imported configurations differ from upstream'
        print('PASS: identical Polygon import/update output on pinned upstream and fork; baseline source hashes verified')
    finally:
        subprocess.run(['docker', 'rm', '-f', name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)


if __name__ == '__main__':
    main()
