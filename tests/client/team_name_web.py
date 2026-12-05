#!/usr/bin/env python3
# Copyright (C) 2026 Ejudge fork contributors.
# Modified by Artem Mirijanyan.
# Distributed under the GNU GPL, version 2 or any later version.

"""Create and exercise only the marked team-registration fixture, contest 6."""

import hashlib
from html.parser import HTMLParser
import http.cookiejar
import json
import os
from pathlib import Path
import pwd
import re
import shutil
import socket
import subprocess
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET


class Page(HTMLParser):
    def __init__(self, source):
        super().__init__()
        self.forms, self.links, self.ids = [], [], {}
        self.form, self.link = None, None
        self.feed(source)

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if attrs.get('id'):
            self.ids[attrs['id']] = attrs
        if tag == 'form':
            self.form = {'action': attrs.get('action', ''), 'fields': {}}
            self.forms.append(self.form)
        elif tag == 'input' and self.form is not None and attrs.get('name'):
            self.form['fields'][attrs['name']] = attrs.get('value', '')
        elif tag == 'a':
            self.link = [attrs.get('href', ''), '']
            self.links.append(self.link)

    def handle_endtag(self, tag):
        if tag == 'form':
            self.form = None
        elif tag == 'a':
            self.link = None

    def handle_data(self, data):
        if self.link is not None:
            self.link[1] += data


def main():
    if os.geteuid() != 0 or socket.gethostname() != 'colima-ejudge-jplag-app':
        raise SystemExit('Run only in the dedicated native application fixture')
    root = Path('/home/judges/000006')
    definition = Path('/home/judges/data/contests/000006.xml')
    marker = root / '.team-name-fixture'
    if (root.exists() or definition.exists()) and not marker.exists():
        raise SystemExit('Refusing to overwrite an existing contest')
    preserved = [Path('/home/judges/data/contests/%06d.xml' % n) for n in range(1, 6)]
    before = [hashlib.sha256(path.read_bytes()).digest() for path in preserved]
    if not marker.exists():
        (root / 'conf').mkdir(parents=True)
        shutil.copytree('/home/judges/000003/problems', root / 'problems')
        config = Path('/home/judges/000003/conf/serve.cfg').read_text()
        config = re.sub(r'^contest_id\s*=.*$', 'contest_id = 6', config, flags=re.M)
        config = re.sub(r'^root_dir\s*=.*$', 'root_dir = "000006"', config, flags=re.M)
        config = re.sub(r'^cr_serialization_key\s*=.*$', 'cr_serialization_key = 22728', config, flags=re.M)
        (root / 'conf/serve.cfg').write_text(config)
        tree = ET.parse('/home/judges/data/contests/000003.xml')
        contest = tree.getroot()
        contest.set('id', '6')
        contest.set('personal', 'no')
        contest.set('disable_name', 'no')
        contest.set('read_only_name', 'no')
        contest.attrib.pop('enable_team_name_setup', None)
        contest.find('root_dir').text = '000006'
        for tag in ('name', 'name_en'):
            element = contest.find(tag)
            if element is not None:
                element.text = 'Team registration fixture'
        tree.write(definition, encoding='utf-8', xml_declaration=True)
        marker.write_text('Team-name regression fixture\n')
        owner = pwd.getpwnam('ejudge')
        for path in [root, *root.rglob('*'), definition]:
            os.chown(path, owner.pw_uid, owner.pw_gid)
        subprocess.run(['mariadb', '-uroot', 'ejudge_app'], input=(
            "INSERT IGNORE INTO cntsregs (user_id,contest_id,status) "
            "SELECT user_id,6,0 FROM logins WHERE login='ejudge';\n"),
            text=True, capture_output=True, check=True, timeout=15)

    base = 'http://localhost:18091'
    complete = root / 'var/team-name-setup/6/1'
    complete.unlink(missing_ok=True)

    def browser():
        return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def request(client, url, data=None, origin=base):
        req = urllib.request.Request(urllib.parse.urljoin(base, url),
                                     data=urllib.parse.urlencode(data).encode() if data is not None else None)
        if data is not None:
            req.add_header('Origin', origin)
        with client.open(req, timeout=30) as response:
            return response.geturl(), response.read().decode()

    def submit(client, url, selected, fields=None):
        data = dict(selected['fields'])
        data.update(fields or {})
        if 'COMMIT changes!' in data.values():
            data = {key: value for key, value in data.items()
                    if not key.startswith('action_') or value == 'COMMIT changes!'}
        return request(client, urllib.parse.urljoin(url, selected['action']), data)

    def login():
        client = browser()
        url, page = request(client, '/new-client?contest_id=6',
                            {'contest_id': 6, 'login': 'ejudge', 'password': 'ejudge', 'action': 2, 'locale_id': 0})
        assert 'SID=' in url, 'Fixture participant login failed'
        return client, url, page

    control = browser()
    url, page = request(control, '/serve-control?locale_id=0')
    form = next(f for f in Page(page).forms if 'password' in f['fields'])
    control_url, page = submit(control, url, form, {'login': 'ejudge', 'password': 'ejudge'})

    def edit(flag, validate=False):
        url, page = request(control, control_url)
        settings = next(href for href, text in Page(page).links if text.strip() == 'Settings'
                        and urllib.parse.parse_qs(urllib.parse.urlsplit(href).query).get('contest_id') == ['6'])
        url, page = request(control, urllib.parse.urljoin(url, settings))
        if 'Continue in this session' in page:
            # Recover only this script's marked fixture after a previously interrupted check.
            selected = next(f for f in Page(page).forms if 'Continue in this session' in f['fields'].values())
            url, page = submit(control, url, selected)
        assert 'BasicDialo_enable_team_name_setup' in page, 'GUI checkbox missing'
        selected = next(f for f in Page(page).forms if 'enable_team_name_setup' in f['fields'])
        data = {'name': 'Team registration fixture', 'name_en': 'Team registration fixture',
                'main_url': '', 'keywords': '', 'comment': '', 'user_contest': '0',
                'default_locale': '', 'personal': '0', 'enable_team_name_setup': str(flag)}
        if validate:
            _, answer = submit(control, url, selected, dict(data, personal='1', enable_team_name_setup='1'))
            assert json.loads(answer)['retval'] != 0, 'Personal contest accepted team setup'
            _, answer = submit(control, url, selected, dict(data, enable_team_name_setup='2'))
            assert json.loads(answer)['retval'] != 0, 'Invalid boolean accepted'
        _, answer = submit(control, url, selected, data)
        assert json.loads(answer)['retval'] == 0, answer
        url, page = request(control, url)
        # This is the existing GUI save operation for the disposable fixture, not a Git commit.
        selected = next(f for f in Page(page).forms if 'COMMIT changes!' in f['fields'].values())
        time.sleep(1.1)
        _, saved = submit(control, url, selected)
        assert 'Contest is saved successfully' in saved, 'GUI fixture save failed'
        assert bool(ET.parse(definition).getroot().get('enable_team_name_setup')) == bool(flag)

    edit(0)
    client, url, page = login()
    assert 'id="ej-team-name-form"' not in page, 'Disabled setting changed the original login'
    edit(1, validate=True)
    for _ in range(40):
        client, url, page = login()
        if 'id="ej-team-name-form"' in page:
            break
        time.sleep(.25)
    assert 'id="ej-team-name-form"' in page, 'First-login form missing'
    assert 'name="surname3"' in page and 'name="team_name"' in page
    form = next(f for f in Page(page).forms if 'team_name' in f['fields'])
    operation = urllib.parse.urljoin(url, form['action'])
    fields = dict(form['fields'], team_name='  Команда  ', surname1='Иванов', surname2=' ', surname3='Петров')
    request(client, operation, fields, origin='https://invalid.example')
    assert not complete.exists(), 'Cross-origin completion accepted'
    _, invalid = submit(client, url, form, {'team_name': ' ', 'surname1': 'Иванов'})
    assert 'id="ej-team-name-form"' in invalid and not complete.exists()
    try:
        _, page = request(client, operation, fields)
        assert complete.exists() and 'id="ej-team-name-form"' not in page, (
            'Team setup did not complete; marker=%s, title=%s' %
            (complete.exists(), re.search(r'<title>(.*?)</title>', page, re.S).group(1)))
        assert 'Команда(Иванов, Петров)' in page, 'Displayed name did not update'
        _, _, page = login()
        assert 'id="ej-team-name-form"' not in page and 'Команда(Иванов, Петров)' in page
        # A stale duplicate POST must not rename an already configured team.
        _, page = request(client, operation, dict(fields, team_name='Other'))
        assert 'Команда(Иванов, Петров)' in page
        complete.unlink()
        client, url, page = login()
        form = next(f for f in Page(page).forms if 'team_name' in f['fields'])
        _, page = submit(client, url, form, {'team_name': 'Команда <&>', 'surname1': 'А', 'surname2': 'Б', 'surname3': 'В'})
        assert 'Команда &lt;&amp;&gt;(А, Б, В)' in page and 'Команда <&>(А, Б, В)' not in page
        login_name = subprocess.check_output(['mariadb', '-uroot', '-N', 'ejudge_app', '-e',
                                             'SELECT login FROM logins WHERE user_id=1'], text=True, timeout=15).strip()
        assert login_name == 'ejudge', 'Authentication login was changed'
    finally:
        complete.unlink(missing_ok=True)
    assert before == [hashlib.sha256(path.read_bytes()).digest() for path in preserved]
    print('PASS: GUI default/enable/disable/save/reload/validation; first-login form, Cyrillic names, skipped empty surname, escaping, one-time completion and unchanged authentication login')
    print('Contest 6 remains enabled and reset for manual first-login testing')


if __name__ == '__main__':
    main()
