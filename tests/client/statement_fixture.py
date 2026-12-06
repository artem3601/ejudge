#!/usr/bin/env python3
# Copyright (C) 2026 Ejudge fork contributors.
# Modified by Artem Mirijanyan.
# Distributed under the GNU GPL, version 2 or any later version.

"""Prepare two finite statement fixtures only in the dedicated local app VM."""

import os
import json
from pathlib import Path
import pwd
import shutil
import socket
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET
import zipfile

CONFIG = '''contest_id = 3
root_dir = "000003"
advanced_layout
contest_time = 0
score_system = "kirov"
enable_continue
team_enable_src_view = 1
problem_navigation = 1
enable_l10n = 1
compile_dir = "/home/judges/compile/var/compile"
enable_language_import

[language]
id = 2
short_name = "gcc"
src_sfx = ".c"

[problem]
abstract
short_name = Generic
use_stdin
use_stdout
use_corr
test_sfx = ".dat"
corr_sfx = ".ans"
time_limit = 1
real_time_limit = 5
max_vm_size = 128M
standard_checker = "cmp_int"

[problem]
id = 1
super = Generic
short_name = A
long_name = "Embedded formulas and samples"
xml_file = "statement.xml"
enable_iframe_statement
standard_checker = "cmp_long_long_seq"

[problem]
id = 2
super = Generic
short_name = B
long_name = "Native XML samples"
xml_file = "statement.xml"
standard_checker = "cmp_int"
'''

HTML = r'''<!doctype html><html><head><meta charset="utf-8">
<style>body{font-family:Arial,sans-serif}.problem-statement{max-width:100%;box-sizing:border-box;padding:12px}pre{white-space:pre;overflow:auto;background:#fafafa;border:1px solid #ccd5e0;padding:8px}.sample-test{max-width:100%}.title{font-weight:bold;margin-top:12px}</style>
<script defer src="/ejudge/mathjax/tex-mml-chtml.js"></script>
</head><body><div class="problem-statement"><h2>Sum of several arrays</h2>
<p id="statement-description">For each array compute \(S=\sum_{i=1}^{n}a_i\). The statement is not part of the sample data.</p>
<p>Each case contains its size and its elements. The first line is the number of cases.</p>
<div class="sample-test"><div class="input"><div class="title">Input</div><pre>\multitest
3
\testcase
3
1 2 3
\testcase
2
10 20
\testcase
4
-1 0 1 5
</pre></div><div class="output"><div class="title">Output</div><pre>\multitest
\testcase
6
\testcase
30
\testcase
5
</pre></div></div>
<h3>Notes</h3><p>\[1+2+3=6,\qquad 10+20=30.\]</p>
<div id="long-statement">''' + ''.join(r'<p>Additional statement paragraph %d: mathematical notation \(a_i\) stays in the document flow.</p>' % i for i in range(25)) + '''</div></div></body></html>'''

HTML_RU = HTML
for source, translated in {
    'Sum of several arrays': 'Суммы массивов',
    'For each array compute': 'Для каждого массива вычислите',
    'The statement is not part of the sample data.': 'Текст условия не является частью примера.',
    'Each case contains its size and its elements. The first line is the number of cases.': 'Каждый тест содержит размер массива и его элементы. Первая строка — количество тестов.',
    '>Input<': '>Входные данные<',
    '>Output<': '>Выходные данные<',
    '>Notes<': '>Примечание<',
    'Additional statement paragraph': 'Дополнительный абзац условия',
    'mathematical notation': 'математическая запись',
    'stays in the document flow.': 'отображается внутри условия.',
}.items():
    HTML_RU = HTML_RU.replace(source, translated)
HTML_EN = HTML.replace('</head>', '<link rel="stylesheet" href="assets/language.css"></head>')
HTML_RU = HTML_RU.replace('</head>', '<link rel="stylesheet" href="assets/language.css"></head>')

XML = '''<?xml version="1.0" encoding="utf-8"?>
<problem><statement language="en_US"><title>Native addition</title><description><p id="native-description">Compute the sum of two numbers.</p></description><input_format><p>Two integers.</p></input_format><output_format><p>Their sum.</p></output_format></statement><examples><example><input>17 25
</input><output>42
</output></example><example><input>-1 1
</input><output>0
</output></example></examples></problem>
'''
XML_RU = '''<statement language="ru_RU"><title>Сложение чисел</title><description><p id="native-description">Вычислите сумму двух чисел.</p></description><input_format><p>Два целых числа.</p></input_format><output_format><p>Их сумма.</p></output_format></statement>'''
XML = XML.replace('<examples>', XML_RU + '<examples>')


def main():
    if os.geteuid() != 0 or socket.gethostname() != 'colima-ejudge-jplag-app':
        raise SystemExit('Run only in the dedicated local application fixture')
    root = Path('/home/judges/000003')
    marker = root / '.statement-fixture'
    if root.exists() and not marker.exists():
        raise SystemExit('Contest 3 is not our fixture')
    root.mkdir(exist_ok=True)
    marker.write_text('Finite statement fixture\n')
    (root / 'conf').mkdir(exist_ok=True)
    (root / 'var').mkdir(exist_ok=True)
    config_path = root / 'conf/serve.cfg'
    changed = not config_path.exists() or config_path.read_text() != CONFIG
    config_path.write_text(CONFIG)
    for problem in ('A', 'B'):
        directory = root / 'problems' / problem
        (directory / 'tests').mkdir(parents=True, exist_ok=True)
        (directory / 'tests/001.dat').write_text('17 25\n')
        (directory / 'tests/001.ans').write_text('42\n')
    (root / 'problems/A/attachments').mkdir(exist_ok=True)
    (root / 'problems/A/tests/001.dat').write_text('3\n3\n1 2 3\n2\n10 20\n4\n-1 0 1 5\n')
    (root / 'problems/A/tests/001.ans').write_text('6\n30\n5\n')
    with tempfile.TemporaryDirectory(prefix='ejudge-polygon-statement-') as name:
        work = Path(name)
        package, packet = work / 'fixture.zip', work / 'packet.cfg'
        output = work / 'problems'
        output.mkdir()
        with zipfile.ZipFile(package, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('problem.xml', '''<problem revision="1" short-name="statement-arrays"><names><name language="english" value="Sum of several arrays"/></names><statements><statement language="russian" type="text/html" charset="UTF-8" path="statements/russian.html"/><statement language="english" type="text/html" charset="UTF-8" path="statements/en/statement.html"/></statements><judging input-file="" output-file=""><testset name="tests"><time-limit>1000</time-limit><memory-limit>134217728</memory-limit><test-count>1</test-count><input-path-pattern>tests/%02d</input-path-pattern><answer-path-pattern>tests/%02d.a</answer-path-pattern><tests><test method="manual" sample="true"/></tests></testset></judging><assets><checker name="std::ncmp.cpp" type="testlib"><source path="files/check.cpp"/></checker></assets></problem>''')
            archive.writestr('statements/russian.html', HTML_RU)
            archive.writestr('statements/en/statement.html', HTML_EN)
            archive.writestr('statements/en/assets/language.css', 'body { --ej-statement-language: en; }\n')
            archive.writestr('statements/assets/language.css', 'body { --ej-statement-language: ru; }\n')
            archive.writestr('tests/01', (root / 'problems/A/tests/001.dat').read_bytes())
            archive.writestr('tests/01.a', (root / 'problems/A/tests/001.ans').read_bytes())
            archive.writestr('files/check.cpp', '#include <fstream>\nint main(int argc,char **argv) { if(argc<4)return 3;std::ifstream a(argv[2]),b(argv[3]);long long x,y;while(b>>y){if(!(a>>x)||x!=y)return 1;}return (a>>x)?1:0;}\n')
        packet.write_text(''.join(f'{key} = {json.dumps(value)}\n' for key, value in {
            'package_file': str(package), 'problem_dir': str(output), 'problem_xml_name': 'problem.xml', 'testset': 'tests'
        }.items()) + 'enable_iframe_statement = 1\nignore_main_solution = 1\nignore_solutions = 1\n')
        result = subprocess.run(['/opt/ejudge/libexec/ejudge/bin/ej-polygon', str(packet)], capture_output=True, text=True, timeout=30)
        if result.returncode:
            raise RuntimeError('Polygon import failed: ' + result.stderr[-2000:])
        imported = output / 'statement-arrays'
        assert (imported / 'attachments/russian.html').read_text() == HTML_RU
        statements = ET.parse(imported / 'statement.xml').getroot().findall('statement')
        assert {stmt.get('language') for stmt in statements} == {'ru_RU', 'en_US'}
        assert (imported / 'attachments/statement_1/statement.html').read_text() == HTML_EN
        old_xml = root / 'problems/A/statement.xml'
        generated = (imported / 'statement.xml').read_bytes()
        changed = changed or not old_xml.exists() or old_xml.read_bytes() != generated
        old_xml.write_bytes(generated)
        shutil.copytree(imported / 'attachments', root / 'problems/A/attachments', dirs_exist_ok=True)
    native_xml = root / 'problems/B/statement.xml'
    changed = changed or not native_xml.exists() or native_xml.read_text() != XML
    native_xml.write_text(XML)
    tree = ET.parse('/home/judges/data/contests/000001.xml')
    tree.getroot().set('id', '3')
    for name in ('name', 'name_en'):
        tree.getroot().find(name).text = 'Statement fixture'
    tree.getroot().find('root_dir').text = '000003'
    contest = Path('/home/judges/data/contests/000003.xml')
    if contest.exists() and 'Statement fixture' not in contest.read_text():
        raise SystemExit('Contest definition belongs to another fixture')
    tree.write(contest, encoding='utf-8', xml_declaration=True)
    owner = pwd.getpwnam('ejudge')
    for path in [root, *root.rglob('*'), contest]:
        os.chown(path, owner.pw_uid, owner.pw_gid)
    subprocess.run(['mariadb', '-uroot', 'ejudge_app'], input=b"INSERT IGNORE INTO cntsregs (user_id,contest_id,status) SELECT user_id,3,0 FROM logins WHERE login IN ('jplag_one','ejudge');\n", check=True, capture_output=True)
    if changed:
        subprocess.run(['/opt/ejudge/libexec/ejudge/bin/ej-contests-control', 'stop'], check=True, capture_output=True)
        subprocess.run(['/opt/ejudge/bin/ejudge-control', '-nu', '-ns', '-no', '-nr', '-nj', '-u', 'ejudge', '-g', 'ejudge', 'start'], check=True, capture_output=True)
    with tempfile.TemporaryDirectory(prefix='ejudge-statement-session-') as name:
        password, session = Path(name) / 'password', Path(name) / 'session'
        password.write_text('ejudge\n')
        password.chmod(0o600)
        cli = ['/opt/ejudge/bin/ejudge-contests-cmd', '3']
        subprocess.run(cli + ['master-login', '-f', str(session), 'ejudge', str(password)], check=True, capture_output=True)
        status = subprocess.check_output(cli + ['get-contest-status', str(session)], text=True).strip()
        if status == 'not started':
            subprocess.run(cli + ['start-contest', str(session)], check=True, capture_output=True)
        elif status != 'running':
            raise RuntimeError('Unexpected fixture state')
        admin = session
        team = Path(name) / 'team'
        accounts = json.loads(Path('/tmp/ejudge-jplag-fixture-auth.json').read_text())
        password.write_text(accounts['jplag_one'] + '\n')
        subprocess.run(cli + ['team-login', '-f', str(team), 'jplag_one', str(password)], check=True, capture_output=True)
        records_file = root / 'var/statement-runs.json'
        records = json.loads(records_file.read_text()) if records_file.exists() else {}
        solutions = {
            'A': '#include <stdio.h>\nint main(void) { int t,n; long long a,s; if(scanf("%d",&t)!=1)return 1; while(t--){if(scanf("%d",&n)!=1)return 1; s=0;while(n--){if(scanf("%lld",&a)!=1)return 1;s+=a;}printf("%lld\\n",s);}return 0;}\n',
            'B': '#include <stdio.h>\nint main(void) { int a,b; if(scanf("%d%d",&a,&b)!=2)return 1;printf("%d\\n",a+b);return 0;}\n',
        }
        for problem, source in solutions.items():
            if problem not in records:
                path = Path(name) / 'solution.c'
                path.write_text(source + '\n/* fixture %d */\n' % time.monotonic_ns())
                records[problem] = int(subprocess.check_output(cli + ['team-submit-run', str(team), problem, 'gcc', str(path)], text=True).strip())
                records_file.write_text(json.dumps(records))
            for _ in range(120):
                verdict = subprocess.check_output(cli + ['run-status', str(admin), str(records[problem])], text=True).split(';')[6]
                if verdict not in ('CQ', 'CG', 'RU', 'PD'):
                    break
                time.sleep(.25)
            assert verdict == 'OK', (problem, verdict)
    print('Prepared contest 3: Polygon-style formulas/case spans and native XML samples')
    print('PASS: both fixture tasks accept genuine compiled C solutions')


if __name__ == '__main__':
    main()
