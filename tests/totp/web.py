#!/usr/bin/env python3
"""Exercise HTTP TOTP forms on a disposable local Ubuntu/MariaDB installation."""
import argparse
import json
import os
import shlex
from pathlib import Path
import subprocess
import tempfile
import time
import uuid


def run(*args, **kwargs):
    return subprocess.run(list(args), check=True, capture_output=True, **kwargs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build-container', default='ejudge-local-6301d96-web')
    parser.add_argument('--db-container', default='ejudge-local-6301d96-db')
    parser.add_argument('--image', default='ejudge-local-ubuntu:6301d96-arm64')
    parser.add_argument('--network', default='ejudge-local-6301d96')
    parser.add_argument('--browser', action='store_true', help='also exercise actual Chrome form submissions from the host')
    parser.add_argument('--jplag', action='store_true', help='reuse only the disposable web fixture for JPlag functional tests')
    args = parser.parse_args()
    if not args.db_container.startswith('ejudge-local-'):
        parser.error('requires the dedicated local fixture database container')
    project = Path(__file__).resolve().parents[2]
    action_source = b'#include <stdio.h>\n#include "ejudge/ej_types.h"\n#include "ejudge/super_proto.h"\n#include "ejudge/new_server_proto.h"\nint main(void) { printf("%d %d %d %d %d %d\\n", SSERV_CMD_USER_DETAIL_PAGE, NEW_SRV_ACTION_REG_LOGIN, NEW_SRV_ACTION_VIEW_SETTINGS, NEW_SRV_ACTION_CHANGE_PASSWORD, SSERV_CMD_USER_PASSWORD_PAGE, SSERV_CMD_USER_CHANGE_PASSWORD_ACTION); }\n'
    if args.jplag:
        action_source = b'#include <stdio.h>\n#include "ejudge/new_server_proto.h"\nint main(void) { printf("%d %d %d %d %d %d\\n", NEW_SRV_ACTION_JPLAG_PAGE, NEW_SRV_ACTION_JPLAG_START, NEW_SRV_ACTION_JPLAG_REPORT, NEW_SRV_ACTION_JPLAG_REVIEW, NEW_SRV_ACTION_JPLAG_DELETE, NEW_SRV_ACTION_MAIN_PAGE); }\n'
    run('docker', 'exec', '-i', args.build_container, 'cc', '-std=gnu17', '-I/src/include',
        '-x', 'c', '-o', '/tmp/ejudge-totp-action-id', '-', input=action_source)
    detail_action, reg_login_action, settings_action, password_action, password_page, admin_password_action = map(int, run('docker', 'exec', args.build_container, '/tmp/ejudge-totp-action-id').stdout.split())
    token = uuid.uuid4().hex[:10]
    name = 'ejudge-totp-web-' + token
    database = 'ejtotp_web_' + token
    username = 'ejtotp_web_' + token
    password = uuid.uuid4().hex + uuid.uuid4().hex

    def sql(statement):
        return run('docker', 'exec', '-i', args.db_container, 'sh', '-c',
                   'MYSQL_PWD="${MARIADB_ROOT_PASSWORD:-$MYSQL_ROOT_PASSWORD}" '
                   'exec mariadb -uroot --batch --skip-column-names',
                   input=statement.encode(), timeout=30).stdout.decode().strip()

    def cp(source, destination):
        run('docker', 'cp', str(source), name + ':' + destination)

    with tempfile.TemporaryDirectory(prefix='ejudge-totp-web-') as directory:
        temporary = Path(directory)
        try:
            sql(f"CREATE DATABASE {database}; CREATE USER '{username}'@'%' IDENTIFIED BY '{password}'; "
                f"GRANT ALL ON {database}.* TO '{username}'@'%';")
            env = temporary / 'web.env'
            env.write_text(f'EJUDGE_MYSQL_DATABASE={database}\nEJUDGE_MYSQL_USER={username}\n'
                           f'EJUDGE_MYSQL_PASSWORD={password}\nEJUDGE_MYSQL_HOST=db\nEJUDGE_MYSQL_PORT=3306\n')
            env.chmod(0o600)
            run('docker', 'create', '--name', name, '--network', args.network, '--env-file', str(env),
                *(['--publish', '127.0.0.1::80'] if args.browser else []),
                '--memory', '1024m', '--pids-limit', '256', '--cpus', '2', '--entrypoint', '/bin/bash', args.image,
                '-ec', 'a2enmod cgid >/dev/null; a2enconf ejudge-local >/dev/null; exec /bin/bash /tmp/ejudge-totp-entrypoint.sh')
            artifacts = {
                '/src/ej-users': '/opt/ejudge/libexec/ejudge/bin/ej-users',
                '/src/ej-contests': '/opt/ejudge/libexec/ejudge/bin/ej-contests',
                '/src/ej-page-gen': '/opt/ejudge/libexec/ejudge/bin/ej-page-gen',
                '/src/plugins/common-mysql/common_mysql.so': '/opt/ejudge/libexec/ejudge/plugins/common_mysql.so',
                '/src/plugins/userlist-mysql/uldb_mysql.so': '/opt/ejudge/libexec/ejudge/plugins/uldb_mysql.so',
                '/src/plugins/userlist-mysql/create-userdb.sql': '/opt/ejudge/share/ejudge/mysql/create-userdb.sql',
                '/usr/lib/aarch64-linux-gnu/libqrencode.so.4': '/usr/lib/aarch64-linux-gnu/libqrencode.so.4',
            }
            artifacts['/src/include/ejudge/config.h'] = '/opt/ejudge/include/ejudge/config.h'
            for binary in ('ej-compile', 'ej-compile-control', 'ej-super-run', 'ej-super-server', 'ej-jobs', 'ej-users-control'):
                artifacts['/src/' + binary] = '/opt/ejudge/libexec/ejudge/bin/' + binary
            artifacts['/src/ejudge-control'] = '/opt/ejudge/bin/ejudge-control'
            for binary in ('new-client', 'serve-control'):
                artifacts['/src/cgi-bin/' + binary] = '/opt/ejudge/libexec/ejudge/cgi-bin/' + binary
            for index, (source, destination) in enumerate(artifacts.items()):
                local = temporary / f'artifact-{index}'
                run('docker', 'cp', '-L', args.build_container + ':' + source, str(local))
                cp(local, destination)
            for header in ('userlist.h', 'userlist_clnt.h', 'userlist_proto.h', 'totp.h', 'server_framework.h', 'ejudge_cfg.h', 'totp_html.h', 'super_html.h', 'new-server.h', 'session_cache.h', 'new_server_proto.h', 'jplag.h'):
                cp(project / 'ejudge/include/ejudge' / header, '/opt/ejudge/include/ejudge/' + header)
            cp(project / 'ejudge/style/jplag.css', '/opt/ejudge/share/ejudge/style/jplag.css')
            cp(project / 'ejudge/csp/contests/priv_header.csp', '/opt/ejudge/share/ejudge/csp/contests/priv_header.csp')
            cp(project / 'ejudge/style/jplag.js', '/opt/ejudge/share/ejudge/style/jplag.js')
            cp(project / 'ejudge/csp/contests/priv_jplag_page.csp', '/opt/ejudge/share/ejudge/csp/contests/priv_jplag_page.csp')
            cp(project / 'ejudge/style/unpriv.js', '/opt/ejudge/share/ejudge/style/unpriv.js')
            cp(project / 'ejudge/style/unpriv3.css', '/opt/ejudge/share/ejudge/style/unpriv3.css')
            for page in ('unpriv_create_api_key.csp', 'priv_create_api_key.csp', 'unpriv_main_page.csp', 'unpriv_main_settings.csp', 'unpriv_header.csp', 'unpriv_menu.csp', 'unpriv_main_run_submit.csp', 'account_totp_settings.csp', 'reg_main_page.csp', 'reg_main_settings.csp'):
                cp(project / 'ejudge/csp/contests' / page, '/opt/ejudge/share/ejudge/csp/contests/' + page)
            cp(project / 'ejudge/csp/super-server/user_detail_page.csp', '/opt/ejudge/share/ejudge/csp/super-server/user_detail_page.csp')
            for page in ('user_password_page.csp', 'user_cnts_password_page.csp', 'password_totp.csp'):
                cp(project / 'ejudge/csp/super-server' / page, '/opt/ejudge/share/ejudge/csp/super-server/' + page)
            cp(project / 'ejudge/csp/contests/priv_main_page.csp', '/opt/ejudge/share/ejudge/csp/contests/priv_main_page.csp')
            entrypoint = (project / 'tests/ubuntu-baseline/entrypoint.sh').read_text()
            ownership = 'chown root:root ' + ' '.join(shlex.quote(path) for path in artifacts.values()) + '\n'
            entrypoint = entrypoint.replace('set -euo pipefail\n', 'set -euo pipefail\n' + ownership, 1)
            entrypoint = entrypoint.replace('unset EJUDGE_MYSQL_PASSWORD', 'python3 /tmp/ejudge-totp-config.py\nunset EJUDGE_MYSQL_PASSWORD', 1)
            (temporary / 'entrypoint.sh').write_text(entrypoint)
            cp(temporary / 'entrypoint.sh', '/tmp/ejudge-totp-entrypoint.sh')
            cp(project / 'tests/ubuntu-baseline/apache.conf', '/etc/apache2/conf-available/ejudge-local.conf')
            (temporary / 'config.py').write_text('''import os, pathlib, pwd, xml.etree.ElementTree as E
owner = pwd.getpwnam('ejudge')
directory = pathlib.Path('/home/judges/data/totp-keys')
directory.mkdir(mode=0o700)
os.chown(directory, owner.pw_uid, owner.pw_gid)
for name, data in [('active', b'1\\n'), ('1.key', os.urandom(32))]:
    path = directory / name
    path.write_bytes(data)
    path.chmod(0o600)
    os.chown(path, owner.pw_uid, owner.pw_gid)
path = pathlib.Path('/home/judges/data/ejudge.xml')
head, tail = path.read_text().rsplit('</config>', 1)
head = head.replace('</caps>', '<cap login="web-admin">FULL_SET</cap></caps>', 1)
path.write_text(head + '<totp_key_dir>' + str(directory) + '</totp_key_dir></config>' + tail)
# This synthetic contest explicitly exercises the existing autoregistration.
config_root = E.parse(path).getroot()
contest_path = pathlib.Path(config_root.findtext('contests_dir') or '/home/judges/data/contests') / '000001.xml'
tree = E.parse(contest_path)
contest = tree.getroot()
for name in ('force_registration', 'autoregister', 'disable_name', 'disable_team_password'):
    contest.set(name, 'yes')
for child in list(contest):
    if child.tag in ('field', 'contestants', 'reserves', 'coaches', 'advisors', 'guests'):
        contest.remove(child)
team_url = contest.find('team_url')
if team_url is None:
    team_url = E.SubElement(contest, 'team_url')
team_url.text = 'http://127.0.0.1/client'
logo_url = contest.find('logo_url')
if logo_url is None:
    logo_url = E.SubElement(contest, 'logo_url')
logo_url.text = '/ejudge/logo3.png?totp-test-logo=1'
tree.write(contest_path, encoding='utf-8', xml_declaration=True)
''')
            if args.jplag:
                with (temporary / 'config.py').open('a') as config:
                    config.write('''
path = pathlib.Path('/home/judges/data/ejudge.xml')
head, tail = path.read_text().rsplit('</config>', 1)
path.write_text(head + '<jplag_java_path>/usr/bin/java</jplag_java_path><jplag_jar_path>/tmp/jplag.jar</jplag_jar_path></config>' + tail)
''')
            cp(temporary / 'config.py', '/tmp/ejudge-totp-config.py')
            cp(project / 'tests/totp/web_http.py', '/tmp/ejudge-totp-http.py')
            run('docker', 'start', name)
            for _ in range(40):
                ready = subprocess.run(['docker', 'exec', name, 'python3', '-c', "import urllib.request; urllib.request.urlopen('http://127.0.0.1/client?contest_id=1', timeout=5).read()"],
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                if ready.returncode == 0:
                    break
                state = run('docker', 'inspect', '--format', '{{.State.Running}}', name).stdout.strip()
                if state != b'true':
                    raise RuntimeError('test web container stopped during setup')
                time.sleep(0.5)
            else:
                diagnostic = subprocess.run(['docker', 'exec', name, 'python3', '-c',
                    "import urllib.request, urllib.error\ntry: urllib.request.urlopen('http://127.0.0.1/client?contest_id=1', timeout=5)\nexcept urllib.error.HTTPError as e: print(e.code, e.read(500).decode(errors='replace'))"], capture_output=True)
                print(diagnostic.stdout.decode(errors='replace')[-600:])
                raise RuntimeError('test web did not become ready')
            if args.jplag:
                cp(project / 'tests/jplag/web_http.py', '/tmp/ejudge-jplag-http.py')
                actions = [detail_action, reg_login_action, settings_action, password_action, password_page, admin_password_action]
                result = run('docker', 'exec', '-e', 'EJUDGE_JPLAG_ACTIONS=' + json.dumps(actions), name,
                             'python3', '/tmp/ejudge-jplag-http.py', timeout=60)
                print(result.stdout.decode().strip())
                return
            sql(f"INSERT INTO {database}.logins (login,password,neverclean) VALUES ('web-totp','test-password',1);")
            uid = int(sql(f"SELECT user_id FROM {database}.logins WHERE login='web-totp';"))
            sql(f'INSERT INTO {database}.cntsregs (user_id,contest_id,status) VALUES ({uid},1,0);')
            state = '1 1 1 0 0 -1 0 0 ' + '00' * 48
            sql(f"INSERT INTO {database}.user_totp (user_id,revision,state) VALUES ({uid},1,'{state}');")
            sql(f"INSERT INTO {database}.logins (login,password,neverclean) VALUES ('web-optional','optional-password',1);")
            optional_uid = int(sql(f"SELECT user_id FROM {database}.logins WHERE login='web-optional';"))
            sql(f'INSERT INTO {database}.cntsregs (user_id,contest_id,status) VALUES ({optional_uid},1,0);')
            sql(f"INSERT INTO {database}.logins (login,password,neverclean) VALUES ('web-password','plain-password',1);")
            plain_uid = int(sql(f"SELECT user_id FROM {database}.logins WHERE login='web-password';"))
            sql(f'INSERT INTO {database}.cntsregs (user_id,contest_id,status) VALUES ({plain_uid},1,0);')
            sql(f"INSERT INTO {database}.logins (login,password,privileged,neverclean) VALUES ('web-admin','admin-password',1,1);")
            admin_uid = int(sql(f"SELECT user_id FROM {database}.logins WHERE login='web-admin';"))
            sql(f"INSERT INTO {database}.user_totp (user_id,revision,state) VALUES ({admin_uid},1,'{state}');")
            sql(f"INSERT INTO {database}.logins (login,password,neverclean) VALUES ('web-reg','reg-password',1),('web-reg-settings','settings-password',1);")
            reg_uid = int(sql(f"SELECT user_id FROM {database}.logins WHERE login='web-reg';"))
            sql(f"INSERT INTO {database}.user_totp (user_id,revision,state) VALUES ({reg_uid},1,'{state}');")
            result = run('docker', 'exec', '-e', 'EJUDGE_TOTP_DETAIL_ACTION=' + str(detail_action), '-e', 'EJUDGE_TOTP_TARGET_UID=' + str(uid), '-e', 'EJUDGE_TOTP_REG_LOGIN_ACTION=' + str(reg_login_action), '-e', 'EJUDGE_TOTP_SETTINGS_ACTION=' + str(settings_action),
                         '-e', 'EJUDGE_TOTP_PASSWORD_ACTION=' + str(password_action),
                         '-e', 'EJUDGE_TOTP_PASSWORD_PAGE=' + str(password_page),
                         '-e', 'EJUDGE_TOTP_ADMIN_PASSWORD_ACTION=' + str(admin_password_action),
                         '-e', 'EJUDGE_TOTP_OPTIONAL_UID=' + str(optional_uid),
                         '-e', 'EJUDGE_TOTP_ADMIN_UID=' + str(admin_uid), name, 'python3', '/tmp/ejudge-totp-http.py', timeout=60)
            print(result.stdout.decode().strip())
            assert sql(f'SELECT COUNT(*) FROM {database}.cookies WHERE user_id={uid} AND mfa_level=1;') == '0'
            assert sql(f'SELECT COUNT(*) FROM {database}.cookies WHERE user_id={optional_uid} AND mfa_level=1;') == '0'
            assert sql(f'SELECT COUNT(*) FROM {database}.cookies WHERE user_id={admin_uid} AND mfa_level=1;') == '0'
            assert sql(f'SELECT state FROM {database}.user_totp WHERE user_id={uid};').split()[2:4] == ['1', '1']
            assert sql(f'SELECT COUNT(*) FROM {database}.cntsregs WHERE user_id={reg_uid} AND contest_id=1 AND status=0;') == '1'
            print('PASS: policy revokes target sessions, preserves the factor and other accounts; post-MFA autoregistration persisted')
            if args.browser:
                for login in ('web-browser', 'web-browser-optional'):
                    sql(f"INSERT INTO {database}.logins (login,password,neverclean) VALUES ('{login}','browser-password',1);")
                    browser_uid = int(sql(f"SELECT user_id FROM {database}.logins WHERE login='{login}';"))
                    sql(f'INSERT INTO {database}.cntsregs (user_id,contest_id,status) VALUES ({browser_uid},1,0);')
                    if login == 'web-browser':
                        sql(f"INSERT INTO {database}.user_totp (user_id,revision,state) VALUES ({browser_uid},1,'{state}');")
                ports = json.loads(run('docker', 'inspect', '--format', '{{json .NetworkSettings.Ports}}', name).stdout)
                port = ports['80/tcp'][0]['HostPort']
                result = run('node', str(project / 'tests/totp/browser.mjs'), 'http://127.0.0.1:' + port, timeout=90)
                print(result.stdout.decode().strip())
        except BaseException as error:
            if isinstance(error, subprocess.CalledProcessError) and error.stderr:
                print(error.stderr.decode(errors="replace").replace(password, "[redacted]")[-3000:])
            logs = subprocess.run(['docker', 'logs', '--tail', '25', name], capture_output=True)
            # Setup logs can contain synthetic default credentials. Keep failure
            # output in the temporary fixture rather than printing all logs.
            component = subprocess.run(['docker', 'exec', name, 'sh', '-c', 'find /home/judges /var/log/ejudge /var/lib/ejudge /var/log/apache2 -maxdepth 4 -type f -name "*.log" -exec tail -35 {} \; 2>/dev/null'], capture_output=True)
            lines = (logs.stdout + logs.stderr + component.stdout + component.stderr).decode(errors='replace').replace(password, '[redacted]').splitlines()
            errors = [line for line in lines if any(word in line.lower() for word in ('error', 'failed', 'not found', 'cannot', 'denied', 'headers', 'totp_set_passwd', 'priv_set_passwd'))]
            print('\n'.join(errors[-12:]))
            raise
        finally:
            subprocess.run(['docker', 'rm', '-f', '-v', name], capture_output=True, check=False)
            sql(f'DROP DATABASE IF EXISTS {database};')
            sql(f"DROP USER IF EXISTS '{username}'@'%';")
    print('PASS: temporary web installation, database, account and keys removed')


if __name__ == '__main__':
    main()
