#!/usr/bin/env python3
# Copyright (C) 2026 Ejudge fork contributors.
# Modified by Artem Mirijanyan.
# Distributed under the GNU GPL, version 2 or any later version.

"""Independent stage verdicts from the genuine GCPC multi-pass validator."""

import json
import os
from pathlib import Path
import resource
import socket
import subprocess
import tempfile


def main():
    if os.geteuid() != 0 or socket.gethostname() != 'colima-ejudge-jplag-app':
        raise SystemExit('Run only in the dedicated native application fixture')
    root = Path('/home/judges/000004')
    if not (root / '.run-twice-fixture').exists():
        raise SystemExit('Prepare the genuine run-twice fixture first')
    source = root / 'source/gcpc2025-jumbledpackets'
    validator = root / 'problems/J/output-validator'
    test = source / 'data/sample/01.in'
    answer = test.with_suffix('.ans')

    def validator_limits():
        resource.setrlimit(resource.RLIMIT_STACK, (128 * 1024 * 1024, 128 * 1024 * 1024))

    with tempfile.TemporaryDirectory(prefix='ejudge-runtwice-stages-') as name:
        work = Path(name)
        model = work / 'official-solution'
        subprocess.run(['g++', '-std=c++17', '-O2', str(source / 'submissions/accepted/niko.cpp'),
                        '-o', str(model)], check=True, capture_output=True, timeout=30)
        encoded = subprocess.run([str(model)], input=test.read_bytes(), capture_output=True, timeout=3)
        assert encoded.returncode == 0

        def check(input_file, output, feedback):
            return subprocess.run([str(validator), str(input_file), str(answer), str(feedback),
                                   'case_sensitive'], input=output, capture_output=True, timeout=5,
                                  preexec_fn=validator_limits).returncode

        invalid_first = work / 'invalid-first'
        invalid_first.mkdir()
        assert check(test, b'xxx\n', invalid_first) == 43
        assert not (invalid_first / 'nextpass.in').exists(), 'A rejected first stage requested continuation'

        feedback = work / 'invalid-second'
        feedback.mkdir()
        assert check(test, encoded.stdout, feedback) == 42
        following = feedback / 'nextpass.in'
        assert following.exists(), 'First-stage acceptance was mistaken for a final verdict'
        second_input = work / 'second.in'
        second_input.write_bytes(following.read_bytes())
        following.unlink()
        assert check(second_input, b'000\n', feedback) == 43
        assert not following.exists(), 'A rejected decoder requested continuation'
        result = {'invalid_first': 'WA', 'valid_first': 'NEXT', 'invalid_second': 'WA'}
        (root / 'var/stage-oracle.json').write_text(json.dumps(result, indent=2))
    print('PASS: official stage oracle rejects invalid encoding, requires a second run and rejects invalid decoding')


if __name__ == '__main__':
    main()
