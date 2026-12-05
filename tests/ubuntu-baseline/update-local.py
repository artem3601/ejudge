#!/usr/bin/env python3
"""Install the built changes into the dedicated localhost Ejudge fixture."""
import gzip
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import urllib.request


WEB = 'ejudge-local-6301d96-web'
DB = 'ejudge-local-6301d96-db'
CONFIG = '/home/judges/data/ejudge.xml'
CONTROL = '/opt/ejudge/bin/ejudge-control'


def docker(*args, **kwargs):
    return subprocess.run(['docker', *args], check=True, capture_output=True, **kwargs)


def shell(script, **kwargs):
    return docker('exec', WEB, 'sh', '-ec', script, **kwargs)


def stop_daemons():
    # The default Docker capabilities can prevent upstream process discovery
    # through /proc/PID/exe after a daemon drops privileges. Scope shutdown to
    # known daemon names and owners inside this dedicated container instead.
    script = '''import os, pathlib, pwd, signal, time
names = {'ej-users', 'ej-super-server', 'ej-super-run', 'ej-jobs', 'ej-contests', 'ej-compile'}
owners = {pwd.getpwnam('ejudge').pw_uid, pwd.getpwnam('ejcompile').pw_uid}
pids = []
for path in pathlib.Path('/proc').iterdir():
    if not path.name.isdigit():
        continue
    try:
        status = (path / 'status').read_text().splitlines()
        uid = next(int(line.split()[2]) for line in status if line.startswith('Uid:'))
        if uid in owners and (path / 'comm').read_text().strip() in names:
            pids.append(int(path.name))
    except FileNotFoundError:
        pass
for pid in pids:
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
for attempt in range(100):
    live = []
    for pid in pids:
        try:
            if pathlib.Path('/proc', str(pid), 'stat').read_text().split(') ', 1)[1].split()[0] != 'Z':
                live.append(pid)
        except FileNotFoundError:
            pass
    if not live:
        break
    time.sleep(0.1)
else:
    raise RuntimeError('Local daemons did not stop gracefully')
'''
    docker('exec', '-i', WEB, 'python3', '-', input=script.encode(), timeout=15)


def main():
    os.umask(0o077)
    ports = json.loads(docker('inspect', '--format', '{{json .NetworkSettings.Ports}}', WEB).stdout)
    assert ports.get('80/tcp') == [{'HostIp': '127.0.0.1', 'HostPort': '18090'}], 'Not the dedicated localhost fixture'
    shell('test -x /src/ej-users; test -x /src/ej-contests; '
          'grep -q "^#define CONF_ENABLE_TOTP 1$" /src/include/ejudge/config.h')
    backup = Path(tempfile.mkdtemp(prefix='ejudge-local-backup-'))
    backup.chmod(0o700)
    stopped = False
    installed = False
    try:
        stop_daemons()
        stopped = True
        # Freeze the fixture before dumping both storage and installed files.
        with (backup / 'database.sql.gz').open('wb') as raw:
            result = docker('exec', DB, 'sh', '-ec',
                            'MYSQL_PWD="${MARIADB_ROOT_PASSWORD:-$MYSQL_ROOT_PASSWORD}" '
                            'exec mariadb-dump -uroot --single-transaction --routines --triggers '
                            '--events --add-drop-database --databases ejudge', timeout=30)
            with gzip.GzipFile(fileobj=raw, mode='wb') as compressed:
                compressed.write(result.stdout)
        (backup / 'database.sql.gz').chmod(0o600)
        archive = backup / 'installation.tar.gz'
        with archive.open('wb') as output:
            subprocess.run(['docker', 'exec', WEB, 'tar', '-czf', '-', '-C', '/',
                            'opt/ejudge', 'home/judges', 'var/lib/ejudge', 'etc/apache2/conf-available/ejudge-local.conf'],
                           stdout=output, stderr=subprocess.PIPE, check=True, timeout=90)
        archive.chmod(0o600)
        (backup / 'README.txt').write_text('Local Ejudge fixture before update.\n'
            'Contains database credentials and account data; keep private.\n'
            'database.sql.gz includes DROP/CREATE DATABASE for the dedicated ejudge database.\n')
        installed = True
        docker('cp', str(Path(__file__).resolve().with_name('apache.conf')),
               WEB + ':/etc/apache2/conf-available/ejudge-local.conf')
        shell('''
cd /src
# Install every ordinary tool as well: old control/CLI binaries cannot parse
# the newly configured TOTP element. local_install does not install suid helpers.
make -s RELEASE=1 local_install
chown root:root /etc/apache2/conf-available/ejudge-local.conf
chmod 0644 /etc/apache2/conf-available/ejudge-local.conf
compile_control_mode=$(stat -c '%a' /opt/ejudge/libexec/ejudge/bin/ej-compile-control)
install -o root -g root -m "$compile_control_mode" ej-compile-control /opt/ejudge/libexec/ejudge/bin/
for binary in ej-users ej-contests ej-page-gen ej-compile ej-super-run ej-super-server ej-jobs ej-users-control; do
  install -o root -g root -m 0755 "$binary" /opt/ejudge/libexec/ejudge/bin/
done
install -o root -g root -m 0755 ejudge-control /opt/ejudge/bin/
for binary in new-client serve-control; do
  install -o root -g root -m 0755 "cgi-bin/$binary" /opt/ejudge/libexec/ejudge/cgi-bin/
done
cd /opt/ejudge/libexec/ejudge/cgi-bin
for binary in new-master new-judge new-register register team judge master; do
  ln -f new-client "$binary"
done
cd /src
install -o root -g root -m 0755 plugins/common-mysql/common_mysql.so plugins/userlist-mysql/uldb_mysql.so /opt/ejudge/libexec/ejudge/plugins/
install -o root -g root -m 0644 plugins/userlist-mysql/create-userdb.sql /opt/ejudge/share/ejudge/mysql/
cp -a include/ejudge/. /opt/ejudge/include/ejudge/
chown -R root:root /opt/ejudge/include/ejudge
install -o root -g root -m 0644 style/unpriv.js /opt/ejudge/share/ejudge/style/
for directory in contests super-server; do
  install -o root -g root -m 0644 csp/"$directory"/*.csp /opt/ejudge/share/ejudge/csp/"$directory"/
done
for locale in ru_RU uk_UA kk_KZ; do
  msgfmt --check -o /opt/ejudge/share/locale/$locale.UTF-8/LC_MESSAGES/ejudge.mo l10n/ejudge.$locale.UTF-8.po
done
/opt/ejudge/bin/ejudge-upgrade-web
apache2ctl configtest
apache2ctl graceful
''', timeout=120)
        setup = '''import os, pathlib, pwd, xml.etree.ElementTree as E
path = pathlib.Path('/home/judges/data/ejudge.xml')
root = E.parse(path).getroot()
directory = pathlib.Path(root.findtext('totp_key_dir') or '/home/judges/data/totp-keys')
owner = pwd.getpwnam('ejudge')
if root.find('totp_key_dir') is None:
    assert not directory.exists(), 'Unexpected existing key directory'
    directory.mkdir(mode=0o700)
    os.chown(directory, owner.pw_uid, owner.pw_gid)
    for name, data in [('active', b'1\\n'), ('1.key', os.urandom(32))]:
        target = directory / name
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.chown(target, owner.pw_uid, owner.pw_gid)
    before, after = path.read_text().rsplit('</config>', 1)
    path.write_text(before + '<totp_key_dir>' + str(directory) + '</totp_key_dir>\\n</config>' + after)
# Remove generated page artifacts; the original sources are in the prefix.
cache = pathlib.Path('/var/lib/ejudge/gen/csp')
for item in cache.rglob('*'):
    if item.is_file() and item.suffix in ('.c', '.o', '.so', '.ds'):
        item.unlink()
'''
        docker('exec', '-i', WEB, 'python3', '-', input=setup.encode(), timeout=10)
        docker('exec', WEB, CONTROL, '-u', 'ejudge', '-g', 'ejudge', 'start', CONFIG, timeout=30)
        stopped = False
        version = docker('exec', DB, 'sh', '-ec',
                         'MYSQL_PWD="${MARIADB_ROOT_PASSWORD:-$MYSQL_ROOT_PASSWORD}" '
                         'exec mariadb -uroot --batch --skip-column-names -e '
                         '"SELECT config_val FROM ejudge.config WHERE config_key=\'version\';"').stdout.strip()
        assert version == b'26', 'Database migration did not finish'
        for _ in range(40):
            try:
                with urllib.request.urlopen('http://127.0.0.1:18090/client?contest_id=1', timeout=5) as response:
                    assert response.status == 200
                    if b'<form' in response.read():
                        break
            except (OSError, AssertionError):
                pass
            time.sleep(0.5)
        else:
            raise RuntimeError('Updated web did not become ready')
        print('PASS: installed changes on http://localhost:18090; TOTP available, no mandatory policy enabled')
        print('Backup:', backup)
    except BaseException:
        print('Update failed. Private backup:', backup)
        if installed:
            stop_daemons()
            with (backup / 'installation.tar.gz').open('rb') as stream:
                subprocess.run(['docker', 'exec', '-i', WEB, 'tar', '-xzf', '-', '-C', '/'],
                               stdin=stream, stdout=subprocess.DEVNULL, check=True, timeout=90)
            with gzip.open(backup / 'database.sql.gz', 'rb') as stream:
                docker('exec', '-i', DB, 'sh', '-ec',
                       'MYSQL_PWD="${MARIADB_ROOT_PASSWORD:-$MYSQL_ROOT_PASSWORD}" exec mariadb -uroot',
                       input=stream.read(), timeout=30)
            stopped = True
            print('Restored previous installation and database.')
        if stopped:
            docker('exec', WEB, CONTROL, '-u', 'ejudge', '-g', 'ejudge', 'start', CONFIG, timeout=30)
        raise


if __name__ == '__main__':
    main()
