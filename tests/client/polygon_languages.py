#!/usr/bin/env python3
# Copyright (C) 2026 Ejudge fork contributors.
# Modified by Artem Mirijanyan.
# Distributed under the GNU GPL, version 2 or any later version.

"""Regress finite single/bilingual Polygon imports without changing a contest."""

import json
from pathlib import Path
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zipfile


def main():
    with tempfile.TemporaryDirectory(prefix='ejudge-polygon-languages-') as name:
        root = Path(name)
        output = root / 'problems'
        output.mkdir()
        package, packet = root / 'problem.zip', root / 'packet.cfg'
        packet.write_text(''.join(f'{key} = {json.dumps(value)}\n' for key, value in {
            'package_file': str(package), 'problem_dir': str(output), 'testset': 'tests', 'problem_xml_name': 'problem.xml'
        }.items()) + 'enable_iframe_statement = 1\nignore_main_solution = 1\nignore_solutions = 1\n')
        for revision, languages in enumerate((['english', 'russian'], ['english'], ['russian']), 1):
            statements = ''.join(f'<statement language="{language}" type="text/html" charset="UTF-8" path="statements/{language}/index.html"/>' for language in languages)
            xml = f'''<problem revision="{revision}" short-name="language-fixture"><names><name language="english" value="Languages"/></names><statements>{statements}</statements><judging input-file="" output-file=""><testset name="tests"><time-limit>1000</time-limit><memory-limit>67108864</memory-limit><test-count>1</test-count><input-path-pattern>tests/%02d</input-path-pattern><answer-path-pattern>tests/%02d.a</answer-path-pattern><tests><test method="manual"/></tests></testset></judging></problem>'''
            xml = xml.replace('</problem>', '<assets><checker name="std::ncmp.cpp" type="testlib"><source path="files/check.cpp"/></checker></assets></problem>')
            with zipfile.ZipFile(package, 'w') as archive:
                archive.writestr('problem.xml', xml)
                archive.writestr('tests/01', '1 2\n')
                archive.writestr('tests/01.a', '3\n')
                archive.writestr('files/check.cpp', '#include <fstream>\nint main(int argc,char **argv){if(argc<4)return 3;std::ifstream a(argv[2]),b(argv[3]);long long x,y;while(b>>y){if(!(a>>x)||x!=y)return 1;}return(a>>x)?1:0;}\n')
                for language in languages:
                    archive.writestr(f'statements/{language}/index.html', f'<html><head><link rel="stylesheet" href="assets/shared.css"/></head><body>{language}</body></html>')
                    archive.writestr(f'statements/{language}/assets/shared.css', f'/* {language} */\n')
            result = subprocess.run(['/opt/ejudge/libexec/ejudge/bin/ej-polygon', str(packet)], capture_output=True, text=True, timeout=30)
            assert result.returncode == 0, result.stderr[-2000:]
            problem = output / 'language-fixture'
            assert (problem / 'statement.xml').exists(), (revision, result.stderr[-2500:])
            nodes = ET.parse(problem / 'statement.xml').getroot().findall('statement')
            assert len(nodes) == len(languages)
            mapping = {'ru_RU': 'russian', 'en_US': 'english'}
            assert {mapping[node.get('language')] for node in nodes} == set(languages)
            assert nodes[0].get('language') == ('ru_RU' if 'russian' in languages else 'en_US')
            for node in nodes:
                relative = node.find('.//iframe').get('src').removeprefix('${getfile}=')
                html = problem / 'attachments' / relative
                language = mapping[node.get('language')]
                assert f'<body>{language}</body>' in html.read_text()
                assert (html.parent / 'assets/shared.css').read_text() == f'/* {language} */\n'
        print('PASS: bilingual and single EN/RU imports, updates, fallback order and colliding language asset names')


if __name__ == '__main__':
    main()
