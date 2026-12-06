#!/usr/bin/env python3
# Copyright (C) 2026 Ejudge fork contributors.
# Modified by Artem Mirijanyan.
# Distributed under the GNU GPL, version 2 or any later version.

"""Install the ordinary Ejudge/JPlag application fixture in its dedicated Ubuntu VM."""

import os
from pathlib import Path
import pwd
import secrets
import shutil
import socket
import stat
import subprocess
import tarfile
import xml.etree.ElementTree as ET


def main():
    if os.geteuid() != 0 or socket.gethostname() != 'colima-ejudge-jplag-app':
        raise SystemExit('Run only as root in the dedicated JPlag application VM')
    marker = Path('/home/judges/data/.jplag-app-ready')
    if marker.exists():
        raise SystemExit('Application fixture is already installed; update it without recreating its data')
    if not Path('/usr/bin/file').is_file():
        raise SystemExit('Install the existing Ejudge runtime dependency: Ubuntu package file')
    os.environ['PATH'] = '/opt/ejudge/bin:' + os.environ['PATH']
    log_path = Path('/tmp/ejudge-jplag-app-setup.log')
    log_path.touch(mode=0o600, exist_ok=True)
    log_path.chmod(0o600)
    with log_path.open('a') as log:
        def run(*args, **kwargs):
            return subprocess.run(list(args), check=True, stdout=log, stderr=subprocess.STDOUT, **kwargs)

        for name, home in [('ejudge', '/home/ejudge'), ('ejexec', '/'), ('ejcompile', '/home/judges/compile')]:
            try:
                pwd.getpwnam(name)
            except KeyError:
                run('useradd', '-U', '-m' if name == 'ejudge' else '-M', '-d', home,
                    '-s', '/bin/bash' if name == 'ejudge' else '/usr/sbin/nologin', name)
        with tarfile.open('/tmp/ejudge-jplag-app-package.tar.gz', 'r:gz') as archive:
            archive.extractall('/')
        owner = pwd.getpwnam('ejudge')
        compiler = pwd.getpwnam('ejcompile')
        for path, group, mode in [('/home/judges', owner.pw_gid, 0o755),
                                  ('/home/judges/data', owner.pw_gid, 0o775),
                                  ('/var/lib/ejudge', owner.pw_gid, 0o755),
                                  ('/var/log/ejudge', owner.pw_gid, 0o755),
                                  ('/home/ej-compile-spool', compiler.pw_gid, 0o775),
                                  ('/home/ej-run-spool', owner.pw_gid, 0o775),
                                  ('/home/ejudge/setup', owner.pw_gid, 0o750)]:
            directory = Path(path)
            directory.mkdir(parents=True, exist_ok=True)
            os.chown(directory, owner.pw_uid, group)
            directory.chmod(mode)
        run('systemctl', 'start', 'mariadb')
        for locale in ('ru_RU', 'uk_UA', 'kk_KZ'):
            run('localedef', '-i', locale, '-f', 'UTF-8', locale + '.UTF-8')
        credentials = Path('/home/judges/data/mysql_password')
        if credentials.exists():
            lines = credentials.read_text().splitlines()
            password = lines[1]
        else:
            password = secrets.token_hex(24)
            credentials.write_text('ejudge_app\n' + password + '\nejudge_app\n127.0.0.1\n3306\n')
            credentials.chmod(0o600)
            os.chown(credentials, owner.pw_uid, owner.pw_gid)
        statements = 'CREATE DATABASE IF NOT EXISTS ejudge_app;\n'
        for host in ('localhost', '127.0.0.1'):
            statements += f"CREATE USER IF NOT EXISTS 'ejudge_app'@'{host}' IDENTIFIED BY '{password}';\n"
            statements += f"GRANT ALL ON ejudge_app.* TO 'ejudge_app'@'{host}';\n"
        run('mariadb', '-uroot', input=statements.encode())
        config_path = Path('/home/judges/data/ejudge.xml')
        if not config_path.exists():
            run('/opt/ejudge/bin/ejudge-setup', '-u', 'ejudge', '-g', 'ejudge', '-b', '-B', cwd='/home/ejudge/setup')
            run('/bin/bash', '-e', 'ejudge-install.sh', cwd='/home/ejudge/setup')
            run('/opt/ejudge/bin/ejudge-configure-compilers', '--batch')

        # Reuse the already exercised container layout; no additional probes.
        safe = Path('/opt/ejudge/share/ejudge/container')
        for name in ('empty', 'root', 'home', 'home/judges/compile', 'var', 'var/tmp',
                     'dev', 'dev/shm', 'dev/mqueue', 'etc', 'etc/alternatives', 'etc/java'):
            (safe / name).mkdir(parents=True, exist_ok=True)
        for name in ('passwd', 'group', 'nsswitch.conf', 'ld.so.cache', 'os-release'):
            if Path('/etc', name).exists():
                shutil.copyfile(Path('/etc', name), safe / 'etc' / name)
        for name, minor in [('null', 3), ('zero', 5), ('random', 8), ('urandom', 9)]:
            target = safe / 'dev' / name
            if not target.exists():
                os.mknod(target, stat.S_IFCHR | 0o666, os.makedev(1, minor))
            target.chmod(0o666)
        java = Path('/usr/lib/jvm/ejudge-jplag-25')
        java.mkdir(parents=True, exist_ok=True)
        with tarfile.open('/tmp/jre.tar.gz', 'r:gz') as archive:
            archive.extractall(java, filter='data')
        java_home = next(path for path in java.iterdir() if path.is_dir())
        jar = Path('/usr/local/share/ejudge-jplag/jplag.jar')
        jar.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile('/tmp/jplag.jar', jar)
        jar.chmod(0o644)
        viewer_parent = Path('/opt/ejudge/share/ejudge/jplag-build')
        viewer_parent.mkdir(exist_ok=True)
        with tarfile.open('/tmp/viewer.tar.gz', 'r:gz') as archive:
            archive.extractall(viewer_parent, filter='data')
        viewer = viewer_parent / 'viewer'
        tree = ET.parse(config_path)
        root = tree.getroot()
        settings = {'jplag_java_path': str(java_home / 'bin/java'), 'jplag_jar_path': str(jar),
                    'jplag_viewer_dir': str(viewer), 'jplag_max_memory': '805306368',
                    'jplag_parallelism': '1', 'jplag_cpu_count': '1'}
        for name, value in settings.items():
            element = root.find(name)
            if element is None:
                element = ET.SubElement(root, name)
            element.text = value
        tree.write(config_path, encoding='utf-8', xml_declaration=True)
        os.chown(config_path, owner.pw_uid, owner.pw_gid)
        compile_log = Path('/home/judges/var/ej-compile.log')
        compile_log.touch(exist_ok=True)
        os.chown(compile_log, owner.pw_uid, compiler.pw_gid)
        compile_log.chmod(0o660)
        # The generated upstream installer resets this spool's group/mode.
        compile_spool = Path('/home/ej-compile-spool')
        os.chown(compile_spool, owner.pw_uid, compiler.pw_gid)
        compile_spool.chmod(0o775)
        serve_config = Path('/home/judges/000001/conf/serve.cfg')
        serve_text = serve_config.read_text()
        serve_text = serve_text.replace('contest_time = 300\n', 'contest_time = 0\n')
        if 'team_enable_src_view' not in serve_text:
            serve_text = serve_text.replace('contest_id = 1\n', 'contest_id = 1\nteam_enable_src_view = 1\n')
        if 'enable_text_form' not in serve_text:
            serve_text = serve_text.replace('short_name = Generic\n', 'short_name = Generic\nenable_text_form = 1\nenable_user_input = 1\n')
        serve_config.write_text(serve_text)
        run('/opt/ejudge/bin/ejudge-upgrade-web')
        for name in ('cgid', 'headers'):
            run('a2enmod', name)
        Path('/etc/apache2/ports.conf').write_text('Listen 127.0.0.1:18091\n')
        vhost = Path('/etc/apache2/sites-available/000-default.conf')
        vhost.write_text(vhost.read_text().replace('*:80>', '*:18091>'))
        apache = Path('/tmp/ejudge-jplag-apache.conf').read_text()
        apache += f'''\nAlias /ejudge/jplag/ "{viewer}/"
<Directory "{viewer}">
    Require all granted
    Options -Indexes
    FallbackResource /ejudge/jplag/index.html
    Header set Referrer-Policy "no-referrer"
    Header set Content-Security-Policy "default-src 'self'; connect-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self' data:; object-src 'none'; base-uri 'self'; frame-ancestors 'self'"
</Directory>
'''
        Path('/etc/apache2/conf-available/ejudge-local.conf').write_text(apache)
        run('a2enconf', 'ejudge-local')
        run('apache2ctl', 'configtest')
        run('/opt/ejudge/bin/ejudge-control', '-u', 'ejudge', '-g', 'ejudge', 'start')
        run('systemctl', 'restart', 'apache2')
        marker.write_text('ejudge-jplag-app\n')
    print('PASS: native Ejudge/MariaDB/JPlag application stand at http://localhost:18091')


if __name__ == '__main__':
    main()
