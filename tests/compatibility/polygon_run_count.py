#!/usr/bin/env python3
# Copyright (C) 2026 Ejudge fork contributors.
# Modified by Artem Mirijanyan.
# Distributed under the GNU GPL, version 2 or any later version.

"""Diagnose whether Polygon's run-count survives the current importer.

This is a finite control package, not the downloaded GCPC task. Equal output
confirms a current limitation; this must change when native support is added.
"""

import argparse
import json
import os
from pathlib import Path
import runpy
import socket
import subprocess
import tempfile
import zipfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-fixture', type=Path, default=Path(__file__).with_name('polygon.py'))
    args = parser.parse_args()
    if os.geteuid() != 0 or socket.gethostname() != 'colima-ejudge-jplag-app':
        raise SystemExit('Run only in the dedicated native application fixture')
    fixture = runpy.run_path(str(args.base_fixture))
    configs = []
    with tempfile.TemporaryDirectory(prefix='ejudge-polygon-run-count-') as name:
        for count in (1, 2):
            root = Path(name, str(count))
            root.mkdir()
            output = root / 'problems'
            output.mkdir()
            package = root / 'fixture.zip'
            xml = fixture['XML'].format(revision=1).replace('<judging input-file=',
                                                           f'<judging run-count="{count}" input-file=')
            with zipfile.ZipFile(package, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr('problem.xml', xml)
                archive.writestr('tests/01', '1 2\n')
                archive.writestr('tests/01.a', '3\n')
                archive.writestr('tests/02', '17 25\n')
                archive.writestr('tests/02.a', '42\n')
                archive.writestr('statements/russian.html', fixture['STATEMENT'])
                archive.writestr('files/check.cpp', fixture['CHECKER'])
                archive.writestr('files/interact.cpp', fixture['INTERACTOR'])
            packet = root / 'packet.cfg'
            packet.write_text(''.join(f'{key} = {json.dumps(value)}\n' for key, value in {
                'package_file': str(package), 'problem_dir': str(output),
                'problem_xml_name': 'problem.xml', 'testset': 'tests'
            }.items()) + 'enable_group_merge = 1\nenable_iframe_statement = 1\nignore_main_solution = 1\nignore_solutions = 1\n')
            result = subprocess.run(['/opt/ejudge/libexec/ejudge/bin/ej-polygon', str(packet)],
                                    capture_output=True, text=True, timeout=30)
            assert ';FAILED;' not in result.stdout + result.stderr, 'Control package import failed'
            config = (output / 'fixture-add/problem.cfg').read_text()
            assert 'interactor_cmd' in config, 'Control package lost its ordinary interactor'
            configs.append('\n'.join(line for line in config.splitlines() if not line.startswith('#')))
    result = {'counts': [1, 2], 'identical_imported_configuration': configs[0] == configs[1]}
    assert result['identical_imported_configuration'], 'Importer behavior changed; inspect native run-twice support'
    marker = Path('/home/judges/000004/.run-twice-fixture')
    if marker.exists():
        (marker.parent / 'var/polygon-run-count.json').write_text(json.dumps(result, indent=2))
    print('CONFIRMED: Polygon run-count=1 and run-count=2 import to identical Ejudge configurations')


if __name__ == '__main__':
    main()
