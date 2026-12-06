#!/usr/bin/env python3

"""Check real ULDB plugins in disposable databases on the local Docker fixture."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import secrets
import subprocess
import tempfile


def run(arguments, **kwargs):
    return subprocess.run(arguments, check=True, capture_output=True, text=True,
                          timeout=45, **kwargs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('upstream', type=Path)
    parser.add_argument('--web', default='ejudge-local-6301d96-web')
    parser.add_argument('--db', default='ejudge-local-6301d96-db')
    args = parser.parse_args()
    if not args.web.startswith('ejudge-local-') or not args.db.startswith('ejudge-local-'):
        parser.error('requires dedicated local Ejudge fixture containers')
    token = secrets.token_hex(6)
    username = 'ejtotp_' + token
    password = secrets.token_hex(24)
    databases = ['ejudge_totp_' + token + suffix for suffix in ('_old', '_new')]
    directory = '/tmp/ejudge-totp-db-' + token

    def sql(statement):
        return run(['docker', 'exec', '-i', args.db, 'sh', '-c',
                    'MYSQL_PWD="${MARIADB_ROOT_PASSWORD:-$MYSQL_ROOT_PASSWORD}" '
                    'exec mariadb -uroot --batch --skip-column-names'],
                   input=statement).stdout.strip()

    def helper(config, mode, check=True):
        result = subprocess.run(['docker', 'exec', args.web, 'timeout', '30',
                                 '/tmp/ejudge-totp-mysql', config, mode],
                                capture_output=True, text=True, timeout=35)
        if check and result.returncode:
            raise RuntimeError(result.stderr)
        return result

    try:
        sql(f"CREATE USER '{username}'@'%' IDENTIFIED BY '{password}';")
        for database in databases:
            sql(f"CREATE DATABASE {database}; GRANT ALL ON {database}.* TO '{username}'@'%';")
        run(['docker', 'exec', args.web, 'mkdir', '-m', '700', '-p',
             directory + '/old', directory + '/new'])
        with tempfile.TemporaryDirectory(prefix='ejudge-totp-config-') as temporary:
            for kind, source, database in zip(('old', 'new'),
                                               (args.upstream, args.source), databases):
                run(['docker', 'cp', str(source / 'plugins/userlist-mysql/create-userdb.sql'),
                     args.web + ':' + directory + '/' + kind + '/create-userdb.sql'])
                path = Path(temporary) / (kind + '.xml')
                path.write_text(f'''<config><userdb_file>{directory}/unused.xml</userdb_file>
<socket_path>{directory}/unused.sock</socket_path><contests_dir>{directory}</contests_dir>
<email_program>/bin/false</email_program><register_url>http://127.0.0.1/</register_url>
<register_email>unused@example.invalid</register_email><plugins>
<plugin type="common" name="mysql"><config>
<host>db</host><user>{username}</user><password>{password}</password>
<database>{database}</database><schema_path>{directory}/{kind}</schema_path>
</config></plugin>
<plugin type="uldb" name="mysql"><config /></plugin>
</plugins></config>''')
                path.chmod(0o600)
                config = directory + '/' + kind + '.xml'
                run(['docker', 'cp', str(path), args.web + ':' + config])
                print(helper(config, 'create').stdout.strip())
                assert sql(f"SELECT config_val FROM {database}.config WHERE config_key='version';") == '26'
                sql(f"INSERT INTO {database}.logins (user_id, login) VALUES (1, 'totp-test');")
                print(helper(config, 'prepare').stdout.strip())
                # Re-enter the migration after both DDL operations have completed.
                sql(f"UPDATE {database}.config SET config_val='25' WHERE config_key='version';")
                helper(config, 'check')
                with ThreadPoolExecutor(max_workers=2) as executor:
                    results = list(executor.map(lambda _: helper(config, 'cas', False), range(2)))
                assert sorted(result.returncode for result in results) == [0, 3], results
                print('PASS: two independent plugin processes, one CAS winner and one rejected replay')
                print(helper(config, 'verify').stdout.strip())
                assert sql(f'SELECT mfa_level FROM {database}.cookies;') == '1'
                sql(f'RENAME TABLE {database}.apikeys TO {database}.apikeys_disabled;')
                print(helper(config, 'rollback').stdout.strip())
                sql(f'RENAME TABLE {database}.apikeys_disabled TO {database}.apikeys;')
                assert sql(f'SELECT mfa_level FROM {database}.cookies;') == '1'
                sql(f'DELETE FROM {database}.cookies; DELETE FROM {database}.logins WHERE user_id=1;')
                assert sql(f'SELECT COUNT(*) FROM {database}.user_totp WHERE user_id=1;') == '0'
                print('PASS: user removal cascades to TOTP state')
    finally:
        for database in databases:
            sql(f'DROP DATABASE IF EXISTS {database};')
        sql(f"DROP USER IF EXISTS '{username}'@'%';")
        run(['docker', 'exec', args.web, 'rm', '-rf', directory])
    print('PASS: isolated SQL databases, account and temporary credentials removed')


if __name__ == '__main__':
    main()
