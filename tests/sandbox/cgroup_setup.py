#!/usr/bin/env python3

"""Check cgroup setup against temporary files without privileges or workloads."""

import argparse
from pathlib import Path
import subprocess
import tempfile


def function(code, name, next_name):
    start = code.index('static void\n' + name + '(')
    end = code.index(next_name, start)
    return code[start:end]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    args = parser.parse_args()
    code = (args.source / 'bin/ej-suid-container.c').read_text()
    declarations = code[code.index('static char cgroup_name['):
                        code.index('static const char *program_name')]
    remove = function(code, 'remove_cgroup', 'static void __attribute__((noreturn))')
    writers = function(code, 'write_buf_to_file_fatal',
                       'static void\nwrite_buf_to_file_if_exists')
    setup = function(code, 'enable_controllers', 'struct CGroupStat')
    harness = r'''
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <unistd.h>

static int limit_processes;
static int limit_cgroup_processes;
static int limit_cpu_count;
static int missing_max;

static void
touch_file(const char *directory, const char *name)
{
    char path[PATH_MAX];
    snprintf(path, sizeof(path), "%s/%s", directory, name);
    int fd = open(path, O_WRONLY | O_CREAT, 0600);
    if (fd < 0 || close(fd) < 0) exit(90);
}

static int
test_mkdir(const char *path, mode_t mode)
{
    int r = mkdir(path, mode);
    if (r < 0) return r;
    const char *base = strrchr(path, '/');
    if (strcmp(base, "/ejudge")) {
        touch_file(path, "cgroup.procs");
        if (missing_max != 1) touch_file(path, "pids.max");
        if (missing_max != 2) {
            touch_file(path, "cpu.max");
            touch_file(path, "cpu.cfs_period_us");
            touch_file(path, "cpu.cfs_quota_us");
        }
    }
    return 0;
}

static int
test_rmdir(const char *path)
{
    char buf[PATH_MAX];
    snprintf(buf, sizeof(buf), "%s/cgroup.procs", path);
    unlink(buf);
    snprintf(buf, sizeof(buf), "%s/pids.max", path);
    unlink(buf);
    snprintf(buf, sizeof(buf), "%s/cpu.max", path);
    unlink(buf);
    snprintf(buf, sizeof(buf), "%s/cpu.cfs_period_us", path);
    unlink(buf);
    snprintf(buf, sizeof(buf), "%s/cpu.cfs_quota_us", path);
    unlink(buf);
    return rmdir(path);
}

#define mkdir test_mkdir
#define rmdir test_rmdir
'''
    harness += declarations + remove
    harness += r'''
static void __attribute__((noreturn, format(printf, 1, 2)))
ffatal(const char *format, ...)
{
    va_list args;
    va_start(args, format);
    vfprintf(stderr, format, args);
    va_end(args);
    remove_cgroup();
    exit(88);
}
'''
    harness += writers + setup
    harness += r'''
int
main(int argc, char **argv)
{
    if (argc != 6) return 2;
    cgroup_v2_detected = atoi(argv[1]);
    limit_processes = atoi(argv[2]);
    limit_cgroup_processes = limit_processes;
    missing_max = atoi(argv[3]);
    limit_cpu_count = atoi(argv[4]);
    if (atoi(argv[5]) > 0) limit_cgroup_processes = atoi(argv[5]);
    create_cgroup();
    if (cgroup_v2_detected) {
        snprintf(cgroup_procs_path, sizeof(cgroup_procs_path),
                 "%s/cgroup.procs", cgroup_unified_path);
    } else {
        snprintf(cgroup_memory_procs_path, sizeof(cgroup_memory_procs_path),
                 "%s/cgroup.procs", cgroup_memory_path);
        snprintf(cgroup_cpu_procs_path, sizeof(cgroup_cpu_procs_path),
                 "%s/cgroup.procs", cgroup_cpu_path);
    }
    move_to_cgroup(getpid());
    printf("%s\n", cgroup_name);
    return 0;
}
'''
    cases = [(version, limit, missing, 0, 0)
             for version in (0, 1) for limit in (5, 40, -1)
             for missing in (0, 1)]
    cases += [(version, 40, missing, cpu_count, 0)
              for version in (0, 1) for missing in (0, 2) for cpu_count in (1, 2)]
    cases += [(version, -1, missing, 1, 128) for version in (0, 1) for missing in (0, 1)]
    for version, limit, missing, cpu_count, cgroup_limit in cases:
        pids_limit = cgroup_limit if cgroup_limit > 0 else limit
        with tempfile.TemporaryDirectory(prefix='ejudge-cgroup-') as directory:
            root = Path(directory)
            tree = root / 'cgroup'
            for base in (tree, tree / 'ejudge', tree / 'memory',
                         tree / 'cpu,cpuacct', tree / 'pids'):
                base.mkdir(parents=True, exist_ok=True)
                (base / 'cgroup.subtree_control').touch()
            source = root / 'setup.c'
            binary = root / 'setup'
            source.write_text(harness.replace('/sys/fs/cgroup', str(tree)))
            subprocess.run(['cc', '-std=c17', '-D_DARWIN_C_SOURCE', '-D_DEFAULT_SOURCE',
                            '-Wall', '-Wextra', '-Werror', '-Wno-unused-variable',
                            '-Wno-sign-compare',
                            '-Wno-format-truncation', str(source), '-o', str(binary)],
                           check=True, timeout=30)
            result = subprocess.run([str(binary), str(version), str(limit), str(missing), str(cpu_count), str(cgroup_limit)],
                                    capture_output=True, text=True, timeout=5)
            if (missing == 1 and pids_limit > 0) or (missing == 2 and cpu_count > 0):
                assert result.returncode == 88, result
                leaves = [path for path in tree.rglob('*')
                          if path.is_dir() and path.parent.name == 'ejudge']
                assert not leaves, leaves
            else:
                assert result.returncode == 0, result.stderr
                name = result.stdout.strip()
                base = tree / 'ejudge' if version else tree / 'pids/ejudge'
                if pids_limit > 0:
                    assert (base / name / 'pids.max').read_text() == str(pids_limit)
                    assert int((base / name / 'cgroup.procs').read_text()) > 0
                elif not version:
                    assert not (base / name).exists()
                if cpu_count:
                    cpu_base = (tree / 'ejudge' if version else tree / 'cpu,cpuacct/ejudge') / name
                    if version:
                        assert (cpu_base / 'cpu.max').read_text() == f'{cpu_count * 100000} 100000'
                    else:
                        assert (cpu_base / 'cpu.cfs_period_us').read_text() == '100000'
                        assert (cpu_base / 'cpu.cfs_quota_us').read_text() == str(cpu_count * 100000)
            print(f'PASS: v{2 if version else 1}, limit={limit}, missing_max={missing}, cpu_count={cpu_count}, cgroup_limit={cgroup_limit}')
    print(f'PASS: {len(cases)} setup cases; no kernel cgroups were modified')


if __name__ == '__main__':
    main()
