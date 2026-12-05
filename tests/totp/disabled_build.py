#!/usr/bin/env python3
"""Build the complete source without TOTP in a disposable local container."""
import argparse
from pathlib import Path
import subprocess
import uuid


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--image', default='ejudge-local-ubuntu:6301d96-arm64')
    args = parser.parse_args()
    source = Path(__file__).resolve().parents[2] / 'ejudge'
    name = 'ejudge-totp-disabled-' + uuid.uuid4().hex[:10]

    def docker(*arguments, **kwargs):
        return subprocess.run(['docker', *arguments], check=True, capture_output=True, **kwargs)

    try:
        docker('create', '--name', name, '--network', 'none', '--memory', '1024m',
               '--pids-limit', '256', '--cpus', '2', '--entrypoint', '/bin/sh',
               args.image, '-c', 'sleep 600')
        docker('start', name)
        docker('exec', name, 'mkdir', '/tmp/source')
        docker('cp', str(source) + '/.', name + ':/tmp/source')
        script = '''set -eu
cd /tmp/source
./configure --prefix=/opt/ejudge --enable-charset=utf-8 --enable-ajax \\
  --enable-local-dir=/var/lib/ejudge --enable-hidden-server-bins \\
  --with-primary-user=ejudge --with-exec-user=ejexec --with-compile-user=ejcompile \\
  --with-httpd-cgi-bin-dir=/usr/lib/cgi-bin --with-httpd-htdocs-dir=/var/www/html \\
  --enable-compile-spool-dir --enable-run-spool-dir --enable-contests-status-dir \\
  --disable-totp --disable-totp-qr
make RELEASE=1 prereq_all
make -j2 RELEASE=1
if ldd ej-users | grep -E 'libcrypto|libqrencode'; then exit 1; fi
for locale in ru_RU uk_UA kk_KZ; do
  msgfmt --check -o /tmp/ejudge-$locale.mo l10n/ejudge.$locale.UTF-8.po
done
'''
        # No installation or change to the persistent build container.
        docker('exec', name, 'sh', '-c', '(' + script + ') > /tmp/build.log 2>&1', timeout=540)
        print('PASS: complete build with TOTP/QR disabled; ej-users has no crypto/QR linkage; catalogs checked')
    except BaseException:
        logs = subprocess.run(['docker', 'exec', name, 'tail', '-35', '/tmp/build.log'], capture_output=True)
        print(logs.stdout.decode(errors='replace'))
        raise
    finally:
        subprocess.run(['docker', 'rm', '-f', '-v', name], capture_output=True, check=False)


if __name__ == '__main__':
    main()
