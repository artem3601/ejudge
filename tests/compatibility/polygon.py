#!/usr/bin/env python3
# Copyright (C) 2026 Ejudge fork contributors.
# Modified by Artem Mirijanyan.
# Distributed under the GNU GPL, version 2 or any later version.

"""Import and update a finite local Polygon fixture using the existing importer."""

import argparse
import json
from pathlib import Path
import re
import subprocess
import tempfile
import zipfile


XML = '''<?xml version="1.0" encoding="UTF-8"?>
<problem revision="{revision}" short-name="fixture-add">
  <names><name language="english" value="Addition fixture"/></names>
  <statements><statement language="russian" type="text/html" charset="UTF-8" path="statements/russian.html"/></statements>
  <judging input-file="" output-file="">
    <testset name="tests">
      <time-limit>1000</time-limit><memory-limit>67108864</memory-limit><test-count>2</test-count>
      <input-path-pattern>tests/%02d</input-path-pattern><answer-path-pattern>tests/%02d.a</answer-path-pattern>
      <tests><test method="manual" group="base"/><test method="manual" group="extra"/></tests>
      <groups>
        <group name="base" points="30" points-policy="complete-group" feedback-policy="complete"/>
        <group name="extra" points="70" points-policy="complete-group" feedback-policy="none">
          <dependencies><dependency group="base"/></dependencies>
        </group>
      </groups>
    </testset>
  </judging>
  <assets>
    <checker name="std::ncmp.cpp" type="testlib"><source path="files/check.cpp"/></checker>
    <interactor><source path="files/interact.cpp"/></interactor>
  </assets>
</problem>
'''
STATEMENT = '<html><body><p>Finite addition fixture: $a+b$.</p></body></html>\n'
CHECKER = '''#include <fstream>
int main(int argc, char **argv)
{
  if (argc < 4) return 6;
  std::ifstream output(argv[2]), answer(argv[3]);
  long actual, expected;
  if (!(answer >> expected)) return 6;
  if (!(output >> actual)) return 5;
  return actual == expected ? 0 : 5;
}
'''
INTERACTOR = '''#include <fstream>
#include <iostream>
int main(int argc, char **argv)
{
  if (argc < 3) return 6;
  std::ifstream input(argv[1]);
  long left, right, answer;
  if (!(input >> left >> right)) return 6;
  std::cout << left << ' ' << right << std::endl;
  if (!(std::cin >> answer)) return 5;
  std::ofstream output(argv[2]);
  if (!(output << answer << std::endl)) return 6;
  return answer == left + right ? 0 : 5;
}
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--binary', default='/opt/ejudge/libexec/ejudge/bin/ej-polygon')
    parser.add_argument('--manifest', action='store_true', help='Print normalized imported configuration for baseline comparison')
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='ejudge-polygon-fixture-') as name:
        root = Path(name)
        output = root / 'problems'
        output.mkdir()
        package = root / 'fixture.zip'
        packet = root / 'packet.cfg'
        packet.write_text(''.join(f'{key} = {json.dumps(value)}\n' for key, value in {
            'package_file': str(package), 'problem_dir': str(output), 'problem_xml_name': 'problem.xml', 'testset': 'tests'
        }.items()) + 'enable_group_merge = 1\nenable_iframe_statement = 1\nignore_main_solution = 1\nignore_solutions = 1\n')
        for revision in (1, 2):
            with zipfile.ZipFile(package, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr('problem.xml', XML.format(revision=revision))
                archive.writestr('tests/01', '1 2\n')
                archive.writestr('tests/01.a', '3\n')
                archive.writestr('tests/02', '17 25\n' if revision == 1 else '20 22\n')
                archive.writestr('tests/02.a', '42\n')
                archive.writestr('statements/russian.html', STATEMENT)
                archive.writestr('files/check.cpp', CHECKER)
                archive.writestr('files/interact.cpp', INTERACTOR)
            for command in ([args.binary, '--check-xml', str(package)], [args.binary, str(packet)]):
                result = subprocess.run(command, cwd=root, capture_output=True, text=True, timeout=30)
                if result.returncode:
                    raise RuntimeError('Polygon fixture failed: ' + result.stderr[-3000:])
            problem = output / 'fixture-add'
            config = (problem / 'problem.cfg').read_text()
            valuer = (problem / 'valuer.cfg').read_text()
            assert re.search(r'standard_checker\s*=\s*"?cmp_long_long_seq', config), config
            assert re.search(r'standard_valuer\s*=\s*"?gvaluer', config), config
            assert re.search(r'enable_group_merge\s*=\s*1', config), config
            assert re.search(r'interactor_cmd\s*=\s*"?interact', config), config
            assert (problem / 'interact.cpp').read_text() == INTERACTOR
            assert 'requires base;' in valuer and 'offline;' in valuer, valuer
            assert 'score 30;' in valuer and 'score 70;' in valuer, valuer
            assert (problem / 'tests/01').read_text() == '1 2\n'
            assert (problem / 'tests/02').read_text() == ('17 25\n' if revision == 1 else '20 22\n')
            assert (problem / 'tests/02.a').read_text() == '42\n'
            assert (problem / 'attachments/russian.html').read_text() == STATEMENT
        interactor = root / 'interactor'
        subprocess.run(['c++', '-std=c++17', '-Wall', '-Wextra', '-Werror', str(problem / 'interact.cpp'), '-o', str(interactor)],
                       check=True, capture_output=True, timeout=30)
        for reply, status in (('3\n', 0), ('4\n', 5)):
            result = subprocess.run([str(interactor), str(problem / 'tests/01'), str(root / 'output'), str(problem / 'tests/01.a')],
                                    input=reply, capture_output=True, text=True, timeout=5)
            assert result.returncode == status and result.stdout == '1 2\n', result
            assert (root / 'output').read_text() == reply
        valuer_binary = str(Path(args.binary).parents[1] / 'checkers/gvaluer')
        # Upstream encodes hidden group scores as -(score + 1).
        for data, expected in (('-1\n0 30 1\n0 70 1\n', '-2\n-3\n100 2 30 -71'),
                               ('-1\n5 0 1\n', '-3\n0 2 0 -1')):
            result = subprocess.run([valuer_binary, str(root / 'user.txt'), str(root / 'jury.txt'), str(problem)],
                                    input=data, capture_output=True, text=True, timeout=5,
                                    env={'PATH': '/usr/bin:/bin', 'EJUDGE': '1', 'EJUDGE_INTERACTIVE': '1', 'EJUDGE_GROUP_MERGE': '1'})
            assert result.returncode == 0 and result.stdout.strip() == expected, result
        manifest = {'problem': '\n'.join(line for line in config.splitlines() if not line.startswith('#')),
                    'valuer': valuer, 'tests': [p.read_text() for p in sorted((problem / 'tests').iterdir())],
                    'statement': (problem / 'attachments/russian.html').read_text()}
        if args.manifest:
            print(json.dumps(manifest, sort_keys=True))
        else:
            print('PASS: real Polygon import/update, checker/interactor, group scores/dependency/visibility, merge flag, tests and statement; imported interactor and gvaluer executed normally')


if __name__ == '__main__':
    main()
