#!/usr/bin/env python3
# Copyright (C) 2026 Ejudge fork contributors.
# Modified by Artem Mirijanyan.
# Distributed under the GNU GPL, version 2 or any later version.

"""Real JPlag/container regression, exclusively inside the disposable test VM."""

import hashlib
import json
import os
from pathlib import Path
import pwd
import resource
import shutil
import socket
import stat
import subprocess
import tarfile
import time
import zipfile


def main():
    if os.geteuid() != 0 or socket.gethostname() != "colima-ejudge-jplag-6301d96":
        raise SystemExit("Requires root in the dedicated ejudge-jplag-6301d96 VM")
    for name, expected in {
        "/tmp/jplag.jar": "5f2c21e8b88ed77134effcb3a5a3ab13d188f6a3e16d401387f7479e92db9aa2",
        "/tmp/jplag-jre.tar.gz": "c6161dcfb365024fbfbcda265343d562d6f821c78dd8e7aeaeaf294893f6ff8b",
    }.items():
        with open(name, "rb") as stream:
            assert hashlib.file_digest(stream, "sha256").hexdigest() == expected
    for name in ("ejudge", "ejexec", "ejcompile"):
        try:
            pwd.getpwnam(name)
        except KeyError:
            subprocess.run(["useradd", "--system", "--user-group", "--no-create-home", name], check=True)
    owner = pwd.getpwnam("ejudge")
    safe = Path("/opt/ejudge/share/ejudge/container")
    for name in ("empty", "root", "home", "var", "var/tmp", "dev", "dev/shm", "dev/mqueue", "etc", "etc/alternatives", "etc/java"):
        (safe / name).mkdir(parents=True, exist_ok=True)
    for name in ("passwd", "group", "nsswitch.conf", "ld.so.cache", "os-release"):
        if Path("/etc", name).exists():
            shutil.copyfile(Path("/etc", name), safe / "etc" / name)
    for name, minor in (("null", 3), ("zero", 5), ("random", 8), ("urandom", 9)):
        target = safe / "dev" / name
        if not target.exists():
            os.mknod(target, stat.S_IFCHR | 0o666, os.makedev(1, minor))
        target.chmod(0o666)
    helper = Path("/opt/ejudge/libexec/ejudge/bin/ej-suid-container")
    helper.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile("/tmp/ej-suid-container", helper)
    helper.chmod(0o4755)
    Path("/tmp/jplag-worker").chmod(0o755)
    java = Path("/usr/lib/jvm/ejudge-jplag-25")
    java.mkdir(parents=True, exist_ok=True)
    with tarfile.open("/tmp/jplag-jre.tar.gz", "r:gz") as archive:
        # The archive is hash verified above; keep its license files intact.
        archive.extractall(java, filter="data")
    java_home = next(item for item in java.iterdir() if item.is_dir())
    jar = Path("/usr/local/share/ejudge-jplag/jplag.jar")
    jar.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile("/tmp/jplag.jar", jar)
    jar.chmod(0o644)

    root = Path("/sys/fs/cgroup")
    (root / "cgroup.subtree_control").write_text("+cpu +memory +pids")
    parent = root / "ejudge"
    parent.mkdir(exist_ok=True)
    # External limits are independent of the helper under test.
    (parent / "pids.max").write_text("256")
    (parent / "memory.max").write_text("1610612736")
    (parent / "memory.swap.max").write_text("0")
    (parent / "cpu.max").write_text("200000 100000")

    private = Path("/var/tmp/ejudge-jplag-test-private")
    if private.exists():
        shutil.rmtree(private)
    private.mkdir(mode=0o700, exist_ok=True)
    os.chown(private, owner.pw_uid, owner.pw_gid)
    work = private / "job"
    work.mkdir(mode=0o700)
    source = """#include <iostream>
#include <vector>
int main() {
  int n; std::cin >> n;
  std::vector<int> numbers(n);
  for (int i = 0; i < n; ++i) std::cin >> numbers[i];
  for (int i = 0; i < n; ++i) {
    for (int j = 0; j + 1 < n - i; ++j) {
      if (numbers[j] > numbers[j + 1]) {
        int value = numbers[j]; numbers[j] = numbers[j + 1]; numbers[j + 1] = value;
      }
    }
  }
  for (int i = 0; i < n; ++i) std::cout << numbers[i] << ' ';
  return 0;
}
"""
    for number in (1, 2):
        directory = work / "input" / f"run_{number:06d}"
        directory.mkdir(parents=True, mode=0o700)
        (directory / "main.cpp").write_text(source if number == 1 else source.replace("numbers", "data"))
    for path in [work, *work.rglob("*")]:
        os.chown(path, owner.pw_uid, owner.pw_gid)
    command = ["runuser", "-u", "ejudge", "--", "/usr/bin/timeout", "75", "/tmp/jplag-worker",
               str(java_home / "bin/java"), str(jar), str(work)]
    observed = False
    inherited_nproc = resource.getrlimit(resource.RLIMIT_NPROC)[0]
    deadline = time.monotonic() + 80
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as process:
        while process.poll() is None:
            if time.monotonic() >= deadline:
                process.kill()
                raise RuntimeError("External worker deadline exceeded")
            for group in parent.iterdir():
                if not group.is_dir():
                    continue
                try:
                    pids = (group / "cgroup.procs").read_text().split()
                    if not pids:
                        continue
                    assert (group / "cpu.max").read_text().strip() == "100000 100000"
                    assert (group / "pids.max").read_text().strip() == "128"
                    assert (group / "memory.max").read_text().strip() == "805306368"
                    for pid in pids:
                        if Path("/proc", pid, "comm").read_text().strip() != "java":
                            continue
                        assert os.readlink(f"/proc/{pid}/ns/net") != os.readlink("/proc/self/ns/net")
                        assert os.readlink(f"/proc/{pid}/ns/pid") != os.readlink("/proc/self/ns/pid")
                        limits = Path("/proc", pid, "limits").read_text().splitlines()
                        nproc = next(line for line in limits if line.startswith("Max processes"))
                        expected_nproc = "unlimited" if inherited_nproc == resource.RLIM_INFINITY else str(inherited_nproc)
                        assert nproc.split()[2] == expected_nproc, nproc
                        observed = True
                except FileNotFoundError:
                    # A completed analysis removes its cgroup and processes.
                    pass
            time.sleep(0.01)
        stdout, stderr = process.communicate(timeout=5)
    if process.returncode != 0:
        print(stderr)
        if (work / "analysis.log").exists():
            print((work / "analysis.log").read_text(errors="replace")[-4000:])
        raise RuntimeError(f"JPlag worker failed: {process.returncode}")
    assert observed, "Real JVM isolation was not observed"
    with zipfile.ZipFile(work / "report.jplag") as report:
        pairs = json.loads(report.read("topComparisons.json"))
        assert len(pairs) == 1 and pairs[0]["similarities"]["AVG"] >= 0.95
    assert not [p for p in parent.iterdir() if p.is_dir()], "Leaked cgroup"
    assert (parent / "pids.current").read_text().strip() == "0"
    assert work.stat().st_uid == owner.pw_uid
    shutil.rmtree(private)
    print("PASS: actual Ejudge worker/JPlag, kernel CPU/memory/pids limits, preserved NPROC, net/PID isolation and cleanup")


if __name__ == "__main__":
    main()
