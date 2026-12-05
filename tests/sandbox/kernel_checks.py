#!/usr/bin/env python3

"""Run finite sandbox probes only in the explicitly prepared disposable VM."""

import argparse
import os
from pathlib import Path
import re
import subprocess
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('helper', type=Path)
    parser.add_argument('probe', type=Path)
    parser.add_argument('--deny-attach', type=Path)
    parser.add_argument('--resource-probe', type=Path)
    args = parser.parse_args()
    marker = Path('/etc/ejudge-security-vm')
    if os.geteuid() != 0 or not marker.exists() or marker.read_text().strip() != 'ejudge-01a22810':
        parser.error('requires root in the prepared, disposable ejudge security VM')
    group = Path('/sys/fs/cgroup/ejudge')
    if (group / 'pids.max').read_text().strip() != '128':
        parser.error('the external ejudge parent pids.max must be 128')
    if (group / 'memory.max').read_text().strip() != '536870912':
        parser.error('the external ejudge parent memory.max must be 512 MiB')
    work = Path('/tmp/ejudge-security')
    work.mkdir(exist_ok=True)
    for mode in ('processes', 'threads'):
        for limit in (8, 16):
            command = [str(args.helper.resolve()),
                       f'-w:{work}:,sf,lu{limit},ls1m,lv256m,lr3000,lt2000',
                       str(args.probe.resolve()), mode]
            result = subprocess.run(command, capture_output=True, text=True, timeout=8)
            assert result.returncode == 0, result.stderr
            assert result.stderr.startswith('e0T'), result.stderr
            match = re.fullmatch(r'created=(\d+) error=(\d+) uid=(\d+)\n', result.stdout)
            assert match, result.stdout
            count, error, uid = map(int, match.groups())
            assert count == limit - 1, (mode, limit, count)
            assert error == 11 and uid != 0, (mode, error, uid)
            assert not [path for path in group.iterdir() if path.is_dir()], 'leaked cgroup'
            print(f'PASS: {mode}, limit={limit}, created={count}, exit=0, cgroup removed')
    result = subprocess.run([str(args.helper.resolve()), f'-w:{work}:,lr2000', '/bin/true'],
                            capture_output=True, text=True, timeout=8)
    assert result.returncode == 0 and result.stderr.startswith('e0T'), result.stderr
    print('PASS: benign /bin/true with default namespaces and seccomp')
    if args.resource_probe:
        output = work / 'output'
        cases = (
            ('memory', ',lR16m,lv128m,mM', 'm'),
            ('cpu', ',lt100', 't'),
            ('files', ',lo16', 'e0T'),
            ('output', f',ro:{output}:,lf64k', 's25T'),
        )
        for mode, limits, verdict in cases:
            result = subprocess.run([str(args.helper.resolve()), f'-w:{work}:,lr3000{limits}',
                                     str(args.resource_probe.resolve()), mode],
                                    capture_output=True, text=True, timeout=8)
            assert result.returncode == 0 and result.stderr.startswith(verdict), result.stderr
            if mode == 'files':
                assert result.stdout == 'opened=13\n', result.stdout
            if mode == 'output':
                assert output.stat().st_size == 65536, output.stat()
            assert not [path for path in group.iterdir() if path.is_dir()], 'leaked resource cgroup'
            print(f'PASS: bounded {mode} probe, result={verdict}')
    command = [str(args.helper.resolve()),
               f'-w:{work}:,sf,mp,ls1m,lv256m,lr3000', str(args.probe.resolve())]
    with subprocess.Popen([*command, 'wait'], stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True) as other:
        time.sleep(0.05)
        result = subprocess.run([*command, 'orphan'], capture_output=True, text=True, timeout=8)
        assert result.returncode == 0 and result.stderr.startswith('e0T'), result.stderr
        output, errors = other.communicate(timeout=8)
        assert other.returncode == 0 and output == 'OK\n' and errors.startswith('e0T'), errors
    print('PASS: cleanup leaves a simultaneous run under the same UID alive')
    for options in ('', ',mp'):
        result = subprocess.run([str(args.helper.resolve()),
                                 f'-w:{work}:,sf,ls1m,lv256m,lr3000{options}',
                                 str(args.probe.resolve()), 'orphan'],
                                capture_output=True, text=True, timeout=8)
        assert result.returncode == 0 and result.stderr.startswith('e0T'), result.stderr
        assert result.stdout.startswith('orphan='), result.stdout
        assert not [path for path in group.iterdir() if path.is_dir()], 'leaked orphan cgroup'
        assert (group / 'pids.current').read_text().strip() == '0', 'surviving child'
        print(f'PASS: orphan cleanup, pid_namespace={not bool(options)}')
    if args.deny_attach:
        environment = dict(os.environ, LD_PRELOAD=str(args.deny_attach.resolve()),
                           EJUDGE_TEST_HIDE_CGROUP_KILL='1')
        result = subprocess.run([str(args.helper.resolve()),
                                 f'-w:{work}:,sf,mp,ls1m,lv256m,lr3000',
                                 str(args.probe.resolve()), 'orphan'],
                                env=environment, capture_output=True, text=True, timeout=8)
        assert result.returncode == 0 and result.stderr.startswith('e0T'), result.stderr
        assert not [path for path in group.iterdir() if path.is_dir()], 'leaked pidfd cgroup'
        print('PASS: orphan cleanup through pidfd fallback without cgroup.kill')
        environment = dict(os.environ, LD_PRELOAD=str(args.deny_attach.resolve()))
        result = subprocess.run([str(args.helper.resolve()), f'-w:{work}:,lr2000', '/bin/true'],
                                env=environment, capture_output=True, text=True, timeout=8)
        assert result.returncode == 1 and result.stderr.startswith('1L'), result.stderr
        assert 'cgroup.procs: Permission denied' in result.stderr, result.stderr
        assert not [path for path in group.iterdir() if path.is_dir()], 'leaked cgroup'
        print('PASS: injected attachment denial reports sandbox failure before exec')


if __name__ == '__main__':
    main()
