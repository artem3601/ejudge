#!/usr/bin/env python3
"""Run the real authentication daemon in a disposable bounded container.

Requires a freshly built /src/ej-users in the build container.
No production database, port, host mount or installed binary is changed.
"""
import argparse
import io
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
import time
import uuid


def docker(*args, **kwargs):
    return subprocess.run(['docker', *args], check=True, **kwargs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build-container', default='ejudge-local-6301d96-web')
    parser.add_argument('--image', default='ejudge-local-ubuntu:6301d96-arm64')
    parser.add_argument('--mysql', action='store_true', help='use an isolated database on the local MariaDB fixture')
    parser.add_argument('--db-container', default='ejudge-local-6301d96-db')
    parser.add_argument('--network', default='ejudge-local-6301d96')
    args = parser.parse_args()
    uid = int(subprocess.check_output(['docker', 'exec', args.build_container, 'id', '-u', 'ejudge'], text=True))
    gid = int(subprocess.check_output(['docker', 'exec', args.build_container, 'id', '-g', 'ejudge'], text=True))
    tests = Path(__file__).resolve().parent
    for source, destination in [('server.c', '/tmp/ejudge-totp-server.c'), ('advance_clock.c', '/tmp/ejudge-totp-clock.c')]:
        docker('cp', str(tests / source), args.build_container + ':' + destination, stdout=subprocess.DEVNULL)
    docker('exec', '-w', '/src', args.build_container, 'sh', '-ec',
           'cc -std=gnu17 -D_GNU_SOURCE -Wall -Wextra -Werror -I. -Iinclude '
           '/tmp/ejudge-totp-server.c libuserlist_clnt.a libcommon.a libplatform.a libcommon.a '
           '-lz -lm -ldl -lexpat -luuid -lcrypto -Llibbacktrace/.libs -lbacktrace '
           '-o /tmp/ejudge-totp-server; '
           'cc -std=gnu17 -Wall -Wextra -Werror -shared -fPIC /tmp/ejudge-totp-clock.c '
           '-ldl -o /tmp/ejudge-totp-clock.so')
    token = uuid.uuid4().hex[:10]
    name = 'ejudge-totp-' + token
    database = 'ejudge_totp_server_' + token
    username = 'ejtotp_server_' + token
    password = uuid.uuid4().hex + uuid.uuid4().hex

    def sql(statement):
        result = subprocess.run(['docker', 'exec', '-i', args.db_container, 'sh', '-c',
                                 'MYSQL_PWD="${MARIADB_ROOT_PASSWORD:-$MYSQL_ROOT_PASSWORD}" '
                                 'exec mariadb -uroot --batch --skip-column-names'],
                                input=statement, text=True, capture_output=True, timeout=30, check=True)
        return result.stdout.strip()

    if args.mysql and not args.db_container.startswith('ejudge-local-'):
        parser.error('SQL tests require a dedicated local fixture')
    with tempfile.TemporaryDirectory(prefix='ejudge-totp-server-') as directory:
        root = Path(directory)
        for source, destination in [('/src/ej-users', 'ej-users'), ('/tmp/ejudge-totp-server', 'client'), ('/tmp/ejudge-totp-clock.so', 'clock.so'), ('/src/ej-users-control', 'ej-users-control')]:
            docker('cp', f'{args.build_container}:{source}', str(root / destination), stdout=subprocess.DEVNULL)
        (root / 'contests').mkdir()
        (root / 'keys').mkdir(mode=0o700)
        (root / 'keys/active').write_text('1\n')
        (root / 'keys/1.key').write_bytes(os.urandom(32))
        for path in (root / 'keys').iterdir():
            path.chmod(0o600)
        (root / 'users.xml').write_text('''<userlist>
<user id="1" privileged="yes" never_clean="yes" last_login="2026/11/29 12:00:00"><login>operator</login><password method="plain">operator-password</password></user>
<user id="2" never_clean="yes" last_login="2026/11/29 12:00:00"><login>plain</login><password method="plain">test-password</password></user>
</userlist>''')
        config = '''<config>
<userdb_file>/fixture/users.xml</userdb_file>
<socket_path>/fixture/users.sock</socket_path>
<contests_dir>/fixture/contests</contests_dir>
<totp_key_dir>/fixture/keys</totp_key_dir>
<email_program>/bin/false</email_program>
<register_url>http://localhost/</register_url>
<register_email>test@localhost</register_email>
<user_map><map system_user="ejudge" local_user="operator"/></user_map>
<caps><cap login="operator">FULL_SET</cap></caps>
</config>'''
        if args.mysql:
            (root / 'plugins').mkdir()
            for source, destination in [('/src/plugins/userlist-mysql/uldb_mysql.so', 'uldb_mysql.so'),
                                        ('/src/plugins/common-mysql/common_mysql.so', 'common_mysql.so')]:
                docker('cp', args.build_container + ':' + source, str(root / 'plugins' / destination), stdout=subprocess.DEVNULL)
            config = config.replace('</config>', f'''<plugin_dir>/fixture/plugins</plugin_dir>
<plugins><plugin type="common" name="mysql"><config show_queries="no">
<host>db</host><user>{username}</user><password>{password}</password><database>{database}</database>
</config></plugin><plugin type="uldb" name="mysql" load="yes" default="yes"><config/></plugin></plugins>
</config>''')
        (root / 'config.xml').write_text(config)
        (root / 'config.xml').chmod(0o600)
        try:
            if args.mysql:
                sql(f"CREATE DATABASE {database}; CREATE USER '{username}'@'%' IDENTIFIED BY '{password}'; "
                    f"GRANT ALL ON {database}.* TO '{username}'@'%';")
                schema = (tests.parent.parent / 'ejudge/plugins/userlist-mysql/create-userdb.sql').read_text()
                sql(f'USE {database}; ' + schema.replace('%1$s', '').replace('%s', ''))
                sql(f"INSERT INTO {database}.logins (user_id,login,password,privileged,neverclean) "
                    "VALUES (1,'operator','operator-password',1,1),(2,'plain','test-password',0,1);")
            docker('create', '--name', name, '--network', args.network if args.mysql else 'none', '--memory', '256m', '--pids-limit', '64',
                   '--cpus', '1', '--env', 'LD_PRELOAD=/fixture/clock.so', '--entrypoint', '/fixture/ej-users', args.image,
                   '-u', 'ejudge', '-g', 'ejudge', '-C', '/fixture', '-nst', '/fixture/config.xml',
                   stdout=subprocess.DEVNULL)
            archive = io.BytesIO()
            with tarfile.open(fileobj=archive, mode='w') as tar:
                for path in sorted(root.rglob('*')):
                    info = tar.gettarinfo(str(path), 'fixture/' + str(path.relative_to(root)))
                    info.uid, info.gid = uid, gid
                    if path.is_file():
                        with path.open('rb') as f:
                            tar.addfile(info, f)
                    else:
                        tar.addfile(info)
                info = tarfile.TarInfo('fixture')
                info.type = tarfile.DIRTYPE
                info.mode = 0o755
                info.uid, info.gid = uid, gid
                tar.addfile(info)
            docker('cp', '-', name + ':/', input=archive.getvalue(), stdout=subprocess.DEVNULL)
            docker('start', name, stdout=subprocess.DEVNULL)
            for _ in range(100):
                ready = subprocess.run(['docker', 'exec', name, 'test', '-S', '/fixture/users.sock'],
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                if ready.returncode == 0:
                    break
                state = subprocess.check_output(['docker', 'inspect', '--format', '{{.State.Running}}', name], text=True).strip()
                if state != 'true':
                    raise RuntimeError('test daemon exited before opening its socket')
                time.sleep(0.1)
            else:
                raise RuntimeError('test socket did not appear')
            docker('exec', '-e', 'EJUDGE_TOTP_TEST_SQL=' + ('1' if args.mysql else ''), '-u', 'ejudge', name, '/fixture/client', '/fixture/users.sock', timeout=30)
            rejected = subprocess.run(['docker', 'exec', name, '/fixture/ej-users-control', '--user-id', '2',
                                       '--confirm-user-id', '1', 'totp-reset', '/fixture/config.xml'], capture_output=True, timeout=10)
            assert rejected.returncode != 0
            rejected = subprocess.run(['docker', 'exec', '-u', 'ejudge', name, '/fixture/ej-users-control', '--user-id', '2',
                                       '--confirm-user-id', '2', 'totp-reset', '/fixture/config.xml'], capture_output=True, timeout=10)
            assert rejected.returncode != 0
            result = docker('exec', name, '/fixture/ej-users-control', '--user-id', '2', '--confirm-user-id', '2',
                            'totp-reset', '/fixture/config.xml', timeout=10, capture_output=True)
            print(result.stdout.decode().strip())
            data = sql(f'SELECT state FROM {database}.user_totp WHERE user_id=2;') if args.mysql else subprocess.check_output(['docker', 'exec', name, 'cat', '/fixture/users.xml'], text=True)
            assert data.startswith('1 ') if args.mysql else '<totp>1 ' in data
            # Reset retains the mandatory flag, which was turned off in the test.
            assert ' 0 0 0 -1 0 0 ' in data
            docker('exec', '-u', 'ejudge', name, '/fixture/client', '/fixture/users.sock', 'password', timeout=15)
            docker('exec', name, '/fixture/ej-users-control', '--user-id', '2', '--confirm-user-id', '2',
                   'totp-reset', '/fixture/config.xml', timeout=10, capture_output=True)
            docker('exec', '-u', 'ejudge', name, '/fixture/client', '/fixture/users.sock', 'expiry', timeout=10)
            docker('exec', name, 'chmod', '0644', '/fixture/keys/1.key')
            docker('exec', '-u', 'ejudge', name, '/fixture/client', '/fixture/users.sock', 'missing-key', timeout=10)
            docker('exec', name, 'chmod', '0600', '/fixture/keys/1.key')
            docker('exec', name, 'rm', '/fixture/keys/1.key')
            docker('exec', '-u', 'ejudge', name, '/fixture/client', '/fixture/users.sock', 'missing-key', timeout=10)
            print('PASS: durable reset and disposable server cleanup')
        except BaseException:
            docker('logs', '--tail', '70', name)
            raise
        finally:
            subprocess.run(['docker', 'rm', '-f', '-v', name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
            if args.mysql:
                sql(f'DROP DATABASE IF EXISTS {database};')
                sql(f"DROP USER IF EXISTS '{username}'@'%';")


if __name__ == '__main__':
    main()
