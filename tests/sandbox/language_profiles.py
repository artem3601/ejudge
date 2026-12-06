#!/usr/bin/env python3

"""Run the upstream language profile function without launching the sandbox."""

import argparse
from pathlib import Path
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('--proposal', type=Path, help='test a proposed patch in a temporary copy')
    args = parser.parse_args()
    code = (args.source / 'bin/ej-suid-container.c').read_text()
    if args.proposal:
        with tempfile.TemporaryDirectory(prefix='ejudge-proposal-') as directory:
            sandbox = Path(directory) / 'bin/ej-suid-container.c'
            sandbox.parent.mkdir()
            sandbox.write_text(code)
            subprocess.run(
                ['patch', '-s', '-p1', '-i', str(args.proposal.resolve())],
                cwd=directory, check=True, timeout=10,
            )
            code = sandbox.read_text()
    start = code.index('static void\napply_language_profiles(void)')
    end = code.index('\nstatic char *\nextract_string(', start)
    profile = code[start:end]
    explicit_limits = 'limit_processes_set' in profile

    harness = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static char *language_name;
static int enable_compile_mode;
static int enable_var;
static int enable_sys_fork;
static int enable_sys_execve;
static int enable_sys_memfd;
static int enable_proc;
static int enable_sys;
static int enable_etc;
static int enable_net_ns = 1;
static int limit_processes;
static long long limit_vm_size = 67108864;
static long long limit_rss_size = -1;
static long long limit_stack_size = -1;
static long long limit_file_size = 1048576;
"""
    harness += profile
    if explicit_limits:
        harness = harness.replace('static int limit_processes;',
                                  'static int limit_processes;\nstatic int limit_processes_set;')
    harness += r"""
int
main(int argc, char **argv)
{
    if (argc != 4) return 2;
    language_name = argv[1];
    limit_processes = atoi(argv[2]);
    apply_language_profiles();
    printf("%d %d %d\n", limit_processes, enable_sys_fork, enable_net_ns);
    return 0;
}
"""
    if explicit_limits:
        harness = harness.replace('    apply_language_profiles();',
                                  '    limit_processes_set = atoi(argv[3]);\n    apply_language_profiles();')
    # These expectations describe the original behavior before hardening.
    cases = (
        ('gcc', 5, (5, 0, 1)),
        ('gcc', 123, (123, 0, 1)),
        ('javac', 5, (40, 1, 1)),
        ('javac', 123, (40, 1, 1)),
        ('gccgo', 123, (20, 1, 1)),
        ('node', 123, (20, 1, 1)),
        ('tsnode', 123, (50, 1, 1)),
        ('postgres', 123, (20, 1, 0)),
        ('ghc', 123, (20, 1, 1)),
    )
    with tempfile.TemporaryDirectory(prefix='ejudge-profile-') as directory:
        source = Path(directory) / 'profile.c'
        executable = Path(directory) / 'profile'
        source.write_text(harness)
        subprocess.run(
            ['cc', '-std=c17', '-Wall', '-Wextra', '-Werror',
             str(source), '-o', str(executable)],
            check=True, timeout=30,
        )
        modes = (0, 1) if explicit_limits else (0,)
        for language, requested, expected, explicit in (
                (*case, explicit) for case in cases for explicit in modes):
            if explicit:
                expected = (requested, *expected[1:])
            result = subprocess.run(
                [str(executable), language, str(requested), str(explicit)],
                check=True, capture_output=True, text=True, timeout=5,
            )
            actual = tuple(map(int, result.stdout.split()))
            if actual != expected:
                raise AssertionError((language, requested, expected, actual))
            print(f'{language}: requested={requested}, effective={actual[0]}, '
                  f'explicit={explicit}, fork={actual[1]}, network_namespace={actual[2]}')
    print(f'PASS: {len(cases) * len(modes)} profile cases')


if __name__ == '__main__':
    main()
