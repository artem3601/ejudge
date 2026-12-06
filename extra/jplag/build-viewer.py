#!/usr/bin/env python3
# Copyright (C) 2026 Ejudge fork contributors.
# Modified by Artem Mirijanyan.
# Distributed under the GNU GPL, version 2 or any later version.

"""Build the optional upstream Viewer, without installing Node dependencies in Ejudge."""

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import tarfile
import tempfile


SOURCE_SHA256 = "2848c920c2107bfea2ef14559aea29118e3ad7a352837cfe6f3ed79a1872c51d"
SOURCE_URL = "https://github.com/jplag/JPlag/archive/refs/tags/v6.3.0.tar.gz"


def digest_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def brand_viewer(root):
    app = root / "report-viewer"
    footer = app / "src/components/VersionRepositoryReference.vue"
    footer.write_text('''<template><div class="text-xs print:hidden">Antiplagiat</div></template>
<script setup lang="ts">
defineProps({ overrideStyle: Boolean, showVersion: Boolean })
</script>
''')
    for path in [app / "index.html", *(app / "src").rglob("*.vue")]:
        text = path.read_text()
        text = re.sub(r'<link\b[^>]*rel="icon"[^>]*>', '<link rel="icon" href="data:," />', text)
        text = re.sub(r'<a\b[^>]*(?:https://github\.com/jplag/)[^>]*>.*?</a\s*>', '', text,
                      flags=re.S | re.I)
        text = re.sub(r'<img\b[^>]*alt="JPlag Logo"[^>]*>', '', text, flags=re.S)
        text = text.replace("JPlag Report Viewer", "Antiplagiat").replace("JPlag Report", "Antiplagiat")
        text = text.replace("JPlag", "Antiplagiat")
        path.write_text(text)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-tar", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--base", default="/ejudge/jplag/", help="Viewer URL below Ejudge's style prefix")
    args = parser.parse_args()
    if not re.fullmatch(r"/(?:[A-Za-z0-9_.-]+/)+", args.base) or any(part in {".", ".."} for part in args.base.split("/")):
        parser.error("Base must be an absolute URL path ending in /, without dot segments")
    if digest_file(args.source_tar) != SOURCE_SHA256:
        parser.error("JPlag 6.3.0 source archive checksum mismatch")
    output = args.output.resolve()
    if output.exists():
        parser.error("Output must not exist; install a completed build separately")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="ejudge-jplag-build-") as temp:
        work = Path(temp)
        source = work / "source"
        source.mkdir()
        total = 0
        with tarfile.open(args.source_tar, "r:gz") as archive:
            for member in archive:
                parts = PurePosixPath(member.name).parts
                if not parts or parts[0] != "JPlag-6.3.0" or ".." in parts:
                    raise RuntimeError("Unexpected source archive path")
                relative = Path(*parts[1:])
                if str(relative) != "LICENSE" and (not relative.parts or relative.parts[0] != "report-viewer"):
                    continue
                target = source / relative
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                elif member.isfile():
                    total += member.size
                    if total > 64 * 1024 * 1024:
                        raise RuntimeError("Source archive exceeds expected size")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with archive.extractfile(member) as stream, target.open("xb") as dest:
                        shutil.copyfileobj(stream, dest)
                else:
                    raise RuntimeError("Links and special files are not allowed in Viewer sources")
        subprocess.run(["patch", "--batch", "-p1", "-i", str(Path(__file__).with_name("viewer.patch").resolve())],
                       cwd=source, check=True)
        env = dict(os.environ, npm_config_cache=str(work / "npm-cache"), npm_config_ignore_scripts="true",
                   npm_config_audit="false", npm_config_fund="false")
        viewer_root = source / "report-viewer"
        brand_viewer(viewer_root)
        for name, directory in (("ejudgeMetadata.ts", "stores"), ("EjudgeSubmission.vue", "components")):
            target = viewer_root / "report-viewer/src" / directory / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(Path(__file__).with_name(name), target)
        subprocess.run(["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"], cwd=viewer_root, env=env, check=True)
        subprocess.run(["npm", "run", "type-check", "--workspace=@jplag/report-viewer"], cwd=viewer_root, env=env, check=True)
        subprocess.run(["npm", "exec", "--workspace=@jplag/report-viewer", "--", "vite", "build", "--base", args.base],
                       cwd=viewer_root, env=env, check=True)
        dist = viewer_root / "report-viewer/dist"
        # Reports belong exclusively to Ejudge's authenticated endpoint.
        if any(dist.rglob("*.jplag")):
            raise RuntimeError("Viewer build unexpectedly contains a report")
        shutil.copy2(source / "LICENSE", dist / "JPLAG-LICENSE.txt")
        (dist / "EJUDGE-INTEGRATION.txt").write_text(
            "JPlag Report Viewer 6.3.0; GPL-3.0.\nModified by Artem Mirijanyan.\n"
            "Offline version checks and authenticated same-origin report loading.\n"
            "Upstream source: " + SOURCE_URL + "\n"
            "Build and patch: Ejudge extra/jplag/build-viewer.py and viewer.patch.\n")
        notices = dist / "licenses"
        notices.mkdir()
        for package_json in sorted((viewer_root / "node_modules").rglob("package.json")):
            package = package_json.parent
            for license_file in package.iterdir():
                if license_file.is_file() and license_file.name.lower() in {"license", "license.md", "license.txt", "copying", "notice"}:
                    relative = package.relative_to(viewer_root / "node_modules")
                    dest = notices / relative / license_file.name
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(license_file, dest)
        manifest = {p.relative_to(dist).as_posix(): digest_file(p) for p in sorted(dist.rglob("*")) if p.is_file()}
        (dist / "manifest.json").write_text(json.dumps({"jplag_version": "6.3.0", "source_sha256": SOURCE_SHA256, "base": args.base, "files": manifest}, indent=2) + "\n")
        if sum(p.stat().st_size for p in dist.rglob("*") if p.is_file()) > 32 * 1024 * 1024:
            raise RuntimeError("Unexpected Viewer output size")
        shutil.copytree(dist, output)
    print("Built offline JPlag Viewer 6.3.0 at", output)


if __name__ == "__main__":
    main()
