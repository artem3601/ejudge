#!/usr/bin/env python3

"""Compare benign Java and Go runs in the disposable security VM."""

import argparse
import os
from pathlib import Path
import subprocess


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('helpers', type=Path, nargs='+')
    args = parser.parse_args()
    marker = Path('/etc/ejudge-security-vm')
    if os.geteuid() != 0 or not marker.exists() or marker.read_text().strip() != 'ejudge-01a22810':
        parser.error('requires root in the prepared, disposable security VM')
    work = Path('/tmp/ejudge-security')
    common = f'-w:{work}:,lr5000,lt3000'
    cases = (
        ('Java', common + ',ol:javac:',
         ['/usr/bin/java', '-XX:ActiveProcessorCount=2', '-Xmx64m',
          '-XX:CompressedClassSpaceSize=32m', '-cp', '/sandbox', 'Hello']),
        ('Go', common + ',ol:gccgo:,lv256m', ['/sandbox/hello-go']),
    )
    for helper in args.helpers:
        for name, options, command in cases:
            result = subprocess.run([str(helper.resolve()), options, *command],
                                    env=dict(os.environ, GOMAXPROCS='2'),
                                    capture_output=True, text=True, timeout=10)
            assert result.returncode == 0, result.stderr
            assert result.stdout == 'OK\n', result.stdout
            assert result.stderr.startswith('e0T'), result.stderr
            print(f'PASS: {helper.name}, {name}, output=OK, exit=0')


if __name__ == '__main__':
    main()
