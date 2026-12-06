#!/usr/bin/env python3
# Copyright (C) 2026 Ejudge fork contributors.
# Modified by Artem Mirijanyan.
# Distributed under the GNU GPL, version 2 or any later version.

"""Run the real CLI using Ejudge's argv builder in a disposable bounded container.

No resource-exhaustion payloads. Only generated C++ text; it is never compiled.
The dependency archives and compiled command driver are supplied outside Git.
"""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import uuid
import zipfile


def docker(*args, binary=False):
    result = subprocess.run(
        ["docker", *map(str, args)], check=True, capture_output=True,
        text=not binary, timeout=90,
    )
    return result.stdout


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--deps-dir", type=Path, required=True)
    parser.add_argument("--command", type=Path, required=True)
    parser.add_argument("--image", default="ejudge-local-ubuntu:6301d96-arm64")
    parser.add_argument("--report", type=Path, help="save the genuine synthetic report for Viewer tests")
    args = parser.parse_args()
    for name, expected in {
        "jplag.jar": "5f2c21e8b88ed77134effcb3a5a3ab13d188f6a3e16d401387f7479e92db9aa2",
        "jre.tar.gz": "c6161dcfb365024fbfbcda265343d562d6f821c78dd8e7aeaeaf294893f6ff8b",
    }.items():
        digest = hashlib.sha256()
        with (args.deps_dir / name).open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        if digest.hexdigest() != expected:
            raise RuntimeError(f"Unverified dependency: {name}")
    name = "ejudge-jplag-test-" + uuid.uuid4().hex[:12]
    created = False
    try:
        with tempfile.TemporaryDirectory(prefix="ejudge-jplag-test-") as temp:
            root = Path(temp)
            root.chmod(0o755)
            fixtures = root / "input"
            fixtures.mkdir(mode=0o755)
            # Identical algorithms with renamed identifiers; explicit IDs map to Ejudge runs.
            source = """#include <iostream>
#include <vector>
int main() {
    int n; std::cin >> n;
    std::vector<int> numbers(n);
    for (int i = 0; i < n; ++i) std::cin >> numbers[i];
    for (int i = 0; i < n; ++i) {
        for (int j = 0; j + 1 < n - i; ++j) {
            if (numbers[j] > numbers[j + 1]) {
                int value = numbers[j];
                numbers[j] = numbers[j + 1];
                numbers[j + 1] = value;
            }
        }
    }
    for (int i = 0; i < n; ++i) std::cout << numbers[i] << ' ';
    return 0;
}
"""
            different = """#include <cstdio>
long fibonacci(long n) {
    if (n <= 1) return n;
    return fibonacci(n - 1) + fibonacci(n - 2);
}
long gcd(long a, long b) {
    return b ? gcd(b, a % b) : a;
}
long choose(long n, long k) {
    if (k == 0 || n == k) return 1;
    return choose(n - 1, k - 1) + choose(n - 1, k);
}
int main() {
    long mode; std::scanf("%ld", &mode);
    switch (mode) {
        case 1: std::printf("%ld", fibonacci(10)); break;
        case 2: std::printf("%ld", gcd(18, 27)); break;
        default: std::printf("%ld", choose(6, 3));
    }
}
"""
            common = """long common_template(long value) {
    long result = 0;
    for (long bit = 0; bit < 16; ++bit) {
        if (value & (1L << bit)) result += bit * bit;
        else result -= bit;
    }
    if (result > 100) return result / 2;
    if (result < -100) return -result;
    return result + value;
}
"""
            base_code = root / "base"
            base_code.mkdir(mode=0o755)
            (base_code / "template.cpp").write_text(common)
            for run_id, text in [(1, source), (2, source.replace("numbers", "data").replace("value", "saved")), (3, different)]:
                directory = fixtures / f"run_{run_id:06d}"
                directory.mkdir(mode=0o755)
                (directory / "main.cpp").write_text(common + text)
            docker("create", "--name", name, "--network", "none", "--cpus", "1",
                   "--memory", "768m", "--memory-swap", "768m", "--pids-limit", "128",
                   "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                   "--ulimit", "nofile=256:256",
                   "--tmpfs", "/tmp:rw,nosuid,nodev,size=128m,mode=1777",
                   args.image, "/bin/sleep", "600")
            created = True
            docker("cp", args.deps_dir / "jplag.jar", name + ":/jplag.jar")
            docker("cp", args.deps_dir / "jre.tar.gz", name + ":/jre.tar.gz")
            docker("cp", args.command, name + ":/jplag-command")
            docker("cp", fixtures, name + ":/input")
            docker("cp", base_code, name + ":/base")
            docker("start", name)
            docker("exec", name, "sh", "-ec",
                   "mkdir /jplag-java; tar --no-same-owner -xzf /jre.tar.gz --strip-components=1 -C /jplag-java; "
                   "chmod -R a+rX /jplag-java; rm /jre.tar.gz")
            command = docker("exec", name, "/jplag-command", "/jplag-java/bin/java", "/jplag.jar",
                             "/input", "/tmp/report.jplag", binary=True)
            argv = [item.decode() for item in command.rstrip(b"\0").split(b"\0")]
            docker("exec", "--user", "65534:65534", name, "/usr/bin/timeout", "75",
                   "/bin/sh", "-c", 'ulimit -f 131072; exec "$@"', "jplag-test",
                   "/usr/bin/env", "-i", "PATH=/usr/bin:/bin", "HOME=/tmp", "TMPDIR=/tmp", "LANG=C.UTF-8", *argv)
            result = root / "report.jplag"
            result.write_bytes(docker("exec", "--user", "65534:65534", name, "cat", "/tmp/report.jplag", binary=True))
            with zipfile.ZipFile(result) as report:
                comparisons = json.loads(report.read("topComparisons.json"))
                matching = [pair for pair in comparisons if {pair["firstSubmission"], pair["secondSubmission"]} == {"run_000001", "run_000002"}]
                assert matching, "Renamed matching solutions absent from report"
                assert matching[0]["similarities"]["AVG"] >= 0.95, matching[0]
                mappings = json.loads(report.read("submissionMappings.json"))
                assert set(mappings["submissionIds"]) == {"run_000001", "run_000002", "run_000003"}, mappings
                info = json.loads(report.read("runInformation.json"))
                assert not info["failedSubmissions"], info["failedSubmissions"]
                assert not any(".." in Path(item).parts or item.startswith("/") for item in report.namelist())
            print("PASS: real JPlag 6.3.0, renamed C++ matches, run IDs, isolated offline execution")
            command = docker("exec", name, "/jplag-command", "/jplag-java/bin/java", "/jplag.jar",
                             "/input", "/tmp/report-base.jplag", "/base", binary=True)
            argv = [item.decode() for item in command.rstrip(b"\0").split(b"\0")]
            docker("exec", "--user", "65534:65534", name, "/usr/bin/timeout", "75",
                   "/bin/sh", "-c", 'ulimit -f 131072; exec "$@"', "jplag-test",
                   "/usr/bin/env", "-i", "PATH=/usr/bin:/bin", "HOME=/tmp", "TMPDIR=/tmp", "LANG=C.UTF-8", *argv)
            result.write_bytes(docker("exec", "--user", "65534:65534", name, "cat", "/tmp/report-base.jplag", binary=True))
            with zipfile.ZipFile(result) as report:
                matches = json.loads(report.read("basecode/run_000001.json"))
                assert matches and sum(item["tokens"] for item in matches) > 20, matches
                pairs = json.loads(report.read("topComparisons.json"))
                assert len(pairs) == 1 and pairs[0]["similarities"]["AVG"] >= 0.95, pairs
            if args.report:
                with args.report.open("xb") as output:
                    output.write(result.read_bytes())
            print("PASS: real JPlag base-code exclusion, remaining algorithm match and genuine report for Viewer")
    finally:
        if created:
            docker("rm", "-f", name)


if __name__ == "__main__":
    main()
