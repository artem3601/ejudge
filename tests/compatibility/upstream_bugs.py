#!/usr/bin/env python3
# Copyright (C) 2026 Ejudge fork contributors.
# Modified by Artem Mirijanyan.
# Distributed under the GNU GPL, version 2 or any later version.

"""Finite regressions for Polygon resources/settings and resume-printing.

Run inside the existing Linux build container. All fixture data and binaries
live in TemporaryDirectory; no running contest or installed binary is changed.
"""

import argparse
import json
from pathlib import Path
import re
import runpy
import subprocess
import tempfile
import zipfile


def run(command, **kwargs):
    result = subprocess.run(command, capture_output=True, text=True, timeout=60, **kwargs)
    assert result.returncode == 0, result.stderr[-5000:]
    return result


def resources(source, root, fixture):
    output = root / 'problems'
    output.mkdir()
    package = root / 'fixture.zip'
    packet = root / 'packet.cfg'
    packet.write_text(''.join(f'{key} = {json.dumps(str(value))}\n' for key, value in {
        'package_file': package, 'problem_dir': output,
        'problem_xml_name': 'problem.xml', 'testset': 'tests'
    }.items()) + 'enable_group_merge = 1\nignore_main_solution = 1\nignore_solutions = 1\n')
    checker = '#include "constants.h"\n#include "helper.h"\n#include "testlib.h"\nint main() { return VALUE + helper() + LIB_VALUE; }\n'
    xml = fixture['XML'].replace('<assets>', '''<files><resources>
      <file path="files/constants.h" type="h.cpp"/>
      <file path="files/helper.h" type="h.cpp"/>
      <file path="files/testlib.h" type="h.cpp"/>
      <file path="files/problem.tex" type="tex"/>
    </resources></files><assets>''').replace('name="std::ncmp.cpp"', 'name="custom-checker"')
    for revision in (1, 2):
        headers = {'constants.h': f'#define VALUE {revision - 1}\n',
                   'helper.h': 'inline int helper() { return 0; }\n',
                   'testlib.h': '#define LIB_VALUE 0\n'}
        with zipfile.ZipFile(package, 'w') as archive:
            for name, text in {'problem.xml': xml.format(revision=revision),
                               'tests/01': '1 2\n', 'tests/01.a': '3\n',
                               'tests/02': '17 25\n', 'tests/02.a': '42\n',
                               'statements/russian.html': fixture['STATEMENT'],
                               'files/check.cpp': checker, 'files/interact.cpp': fixture['INTERACTOR'],
                               'files/problem.tex': 'ignored legacy resource',
                               **{'files/' + name: text for name, text in headers.items()}}.items():
                archive.writestr(name, text)
        result = run([str(source / 'ej-polygon'), str(packet)])
        assert ';FAILED;' not in result.stdout + result.stderr, result.stderr
        problem = output / 'fixture-add'
        for name, text in headers.items():
            assert (problem / name).read_text() == text, name
        assert not (problem / 'problem.tex').exists()
        run(['g++', '-Wall', '-Wextra', '-Werror', '-fsyntax-only', str(problem / 'check.cpp')])
    print('PASS: all Polygon headers imported/updated and checker compiles; legacy problem.tex exclusion preserved')


def printing(source, root):
    text = (source / 'lib/new_server_html_4.c').read_text()
    start = text.index('  case NEW_SRV_ACTION_PRINT_SUSPEND:', text.index('cmd_operation('))
    block = text[start:text.index('  case NEW_SRV_ACTION_SET_JUDGING_MODE:', start)]
    harness = '''#include <assert.h>
#define NEW_SRV_ACTION_PRINT_SUSPEND 1
#define NEW_SRV_ACTION_PRINT_RESUME 2
#define serve_update_status_file(...) (++writes)
int main(void) {
  struct { int enable_printing; } global_data = {1}, *global = &global_data;
  struct { int printing_suspended; } state = {0}, *cs = &state;
  int writes = 0;
  for (int pass = 0; pass < 2; ++pass) {
    global->enable_printing = !pass;
    for (int action = 1; action <= 2; ++action) {
      switch (action) {
''' + block + '''      }
      assert(cs->printing_suspended == (!pass && action == 1));
    }
  }
  assert(writes == 2);
  return 0;
}
'''
    file = root / 'printing.c'
    file.write_text(harness)
    run(['cc', '-std=c17', '-Wall', '-Wextra', '-Werror', str(file), '-o', str(root / 'printing')])
    run([str(root / 'printing')])
    print('PASS: original command cases suspend/resume printing; disabled printing remains unchanged')


def settings(source, root):
    text = (source / 'lib/super_html_6.c').read_text()
    prefix = text[:text.index('void\nsuper_html_6_force_link')]
    start = text.index('static int\nss_update_polygon_problem_settings(')
    helper = text[start:text.index('\nint\nsuper_serve_op_DOWNLOAD_CLEANUP_ACTION(', start)]
    harness = prefix + helper + '''
int main(int argc, char **argv) {
  if (argc != 6) return 2;
  struct ejudge_cfg *config = ejudge_cfg_parse(argv[1], 1);
  if (!config || contests_set_directory((unsigned char *) argv[2]) < 0) return 3;
  struct update_state us = { .update_mode = 1, .contest_id = 999001,
                            .working_dir = (unsigned char *) argv[3],
                            .status_file = (unsigned char *) argv[4] };
  struct sid_state ss = { .update_state = &us };
  struct http_request_info phr = { .config = config, .ss = &ss, .login = (unsigned char *) argv[5] };
  if (!strcmp(argv[5], "locked")) {
    ej_ip_t ip = { 0 };
    struct sid_state *editor = sid_state_add(1, 2, &ip, 1, (unsigned char *) "ejudge", NULL);
    if (contests_load(999001, &editor->edited_cnts) < 0) return 4;
    phr.login = (unsigned char *) "ejudge";
  }
  int r = ss_update_polygon_problem_settings(stderr, &phr);
  if (r >= 0) {
    struct sid_state check = { 0 };
    if (contests_load(999001, &check.edited_cnts) < 0) return 5;
    super_html_load_serve_cfg(check.edited_cnts, config, &check);
    if (!check.global || check.serve_parse_errors) return 6;
    for (int i = 1; i < check.prob_a; ++i) {
      struct section_problem_data *prob = check.probs[i];
      if (prob) printf("%d|%s|%s|%s\\n", i,
                       prob->test_score_list ? (char *) prob->test_score_list : "",
                       prob->open_tests ? (char *) prob->open_tests : "",
                       prob->final_open_tests ? (char *) prob->final_open_tests : "");
    }
    super_serve_clear_edited_contest(&check);
  }
  return r < 0 ? 1 : 0;
}
'''
    file = root / 'settings.c'
    file.write_text(harness)
    # Reuse the real server's globals/hooks; rename its entry point only.
    run(['objcopy', '--redefine-sym', 'main=ejudge_test_server_main',
         str(source / 'bin/ej-super-server.o'), str(root / 'server.o')])
    libraries = ['-lz', '-lm', '-lexpat', '-ldl', '-luuid', '-lmongoc-1.0', '-lbson-1.0',
                 '-lrt', '-lqrencode', '-lbacktrace']
    run(['cc', '-std=gnu17', '-D_GNU_SOURCE', '-Wno-pointer-sign', '-I' + str(source),
         '-I' + str(source / 'include'), str(file), str(root / 'server.o'), str(source / 'version.o'),
         '-L' + str(source / 'libbacktrace/.libs'), '-rdynamic', '-Wl,--start-group',
         str(source / 'libcommon.a'), str(source / 'libuserlist_clnt.a'), str(source / 'libplatform.a'),
         '-Wl,--end-group', *libraries, '-o', str(root / 'settings')])
    contests = root / 'contests'
    contests.mkdir()
    contest = root / 'contest'
    (contest / 'conf').mkdir(parents=True)
    working = root / 'download'
    working.mkdir()
    (contests / '999001.xml').write_text(f'''<contest id="auto" managed="yes">
<name>Temporary Polygon regression</name><root_dir>{contest}</root_dir>
<caps><cap login="ejudge">MASTER_SET,</cap></caps></contest>''')
    old = 'test_score_list = "30 70"\nopen_tests = "1-1:brief,2-2:hidden"\nfinal_open_tests = "1-2:full"\n'
    new = 'test_score_list = "40 60"\nopen_tests = "1-2:brief"\n'
    # Keep the actual local compiler configuration; replace only this temporary copy's problems.
    original = Path('/home/judges/000001/conf/serve.cfg').read_text().split('[problem]', 1)[0]
    original = re.sub(r'^contest_id\s*=.*$', 'contest_id = 999001', original, flags=re.M)
    original = re.sub(r'^root_dir\s*=.*$', f'root_dir = "{contest}"', original, flags=re.M)
    original = re.sub(r'^score_system\s*=.*$', 'score_system = "kirov"', original, flags=re.M)
    names = ('updated', 'manual', 'failed', 'actual')
    cfg = original
    for number, name in enumerate(names, 1):
        problem = contest / 'problems' / name
        problem.mkdir(parents=True)
        (working / f'problem-{number}.cfg').write_text(f'[problem]\ninternal_name = "{name}"\n' + old)
        (problem / 'problem.cfg').write_text(f'[problem]\ninternal_name = "{name}"\n' + new)
        fields = old.replace('30 70', '25 75').replace('1-1:brief,2-2:hidden', '1-2:full') if name == 'manual' else old
        cfg += f'\n[problem]\nid = {number}\nshort_name = "{chr(64 + number)}"\ninternal_name = "{name}"\nextid = "polygon:{number}"\n' + fields
    path = contest / 'conf/serve.cfg'
    path.write_text(cfg)
    path.chmod(0o640)
    status = working / 'status'
    status.write_text('1\n4\n1;UPDATED;1;updated;\n2;UPDATED;2;manual;\n3;FAILED;3;failed;\n4;ACTUAL;4;actual;\n')
    command = [str(root / 'settings'), '/home/judges/data/ejudge.xml', str(contests), str(working), str(status)]
    denied = subprocess.run(command + ['unprivileged-test'], capture_output=True, text=True, timeout=30)
    assert denied.returncode == 1 and path.read_text() == cfg, denied.stderr
    locked = subprocess.run(command + ['locked'], capture_output=True, text=True, timeout=30)
    assert locked.returncode == 1 and path.read_text() == cfg, locked.stderr
    saved = working / 'problem-1.cfg'
    old_snapshot = saved.read_text()
    saved.write_text('[problem]\ninvalid_setting = 1\n')
    invalid = subprocess.run(command + ['ejudge'], capture_output=True, text=True, timeout=30)
    assert invalid.returncode == 1 and path.read_text() == cfg, invalid.stderr
    saved.write_text(old_snapshot)
    result = run(command + ['ejudge'])
    assert '1|40 60|1-2:brief|\n' in result.stdout, result.stdout
    assert '2|25 75|1-2:full|\n' in result.stdout, result.stdout
    assert '3|30 70|1-1:brief,2-2:hidden|1-2:full\n' in result.stdout, result.stdout
    sections = path.read_text().split('[problem]')[1:]
    assert len(sections) == 4, path.read_text()
    assert '"40 60"' in sections[0] and '"1-2:brief"' in sections[0], sections[0]
    assert 'final_open_tests' not in sections[0], sections[0]
    assert '"25 75"' in sections[1] and '"1-2:full"' in sections[1], sections[1]
    for section in sections[2:]:
        assert '"30 70"' in section and '"1-1:brief,2-2:hidden"' in section, section
    assert path.stat().st_mode & 0o777 == 0o640
    before = path.read_bytes()
    run(command + ['ejudge'])
    assert path.read_bytes() == before, 'Completing the same update twice changed the configuration'
    status.write_text('127\n0\n')
    run(command + ['ejudge'])
    assert path.read_bytes() == before, 'Failed downloader modified the configuration'
    assert not list(path.parent.glob('serve.cfg.*'))
    print('PASS: real parser/writer merge, obsolete value removal, manual overrides, partial/failed updates, editor lock, permission denial, invalid input, file mode and repeat completion')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=Path('/src'))
    parser.add_argument('--fixture', type=Path, default=Path(__file__).with_name('polygon.py'))
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='ejudge-upstream-bugs-') as name:
        root = Path(name)
        resources(args.source, root, runpy.run_path(str(args.fixture)))
        printing(args.source, root)
        settings(args.source, root)


if __name__ == '__main__':
    main()
