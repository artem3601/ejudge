#!/usr/bin/env python3
# Copyright (C) 2026 Ejudge fork contributors.
# Modified by Artem Mirijanyan.
# Distributed under the GNU GPL, version 2 or any later version.

"""Exercise the actual team-name formatter, completion state and XML setting."""

import argparse
from pathlib import Path
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=Path('/src'))
    args = parser.parse_args()
    source = (args.source / 'lib/new_server_html.c').read_text()
    start = source.index('static int\nformat_team_name(')
    formatter = source[start:source.index('\nstatic void\nunpriv_team_name_setup_save(', start)]
    source = (args.source / 'lib/serve_2.c').read_text()
    start = source.index('int\nserve_team_name_setup_required(')
    markers = source[start:source.index('int\nserve_is_problem_deadlined(', start)]
    harness = r'''
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <ctype.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
struct global_data { unsigned char *var_dir; int contest_id; };
struct state { struct global_data *global; int contest_id; };
typedef struct state *serve_state_t;
struct contest_desc { int id, enable_team_name_setup, personal, disable_name, read_only_name; };
''' + formatter + markers + r'''
int main(int argc, char **argv) {
  assert(argc == 2);
  const unsigned char *fields[4] = { (unsigned char *) "  Команда  ", (unsigned char *) "Иванов",
                                   (unsigned char *) "  ", (unsigned char *) " Петров " };
  unsigned char out[513];
  assert(format_team_name(out, sizeof(out), fields) == 0);
  assert(!strcmp((char *) out, "Команда(Иванов, Петров)"));
  fields[2] = (unsigned char *) "Сидоров";
  assert(format_team_name(out, sizeof(out), fields) == 0);
  assert(!strcmp((char *) out, "Команда(Иванов, Сидоров, Петров)"));
  fields[1] = fields[2] = fields[3] = NULL;
  assert(format_team_name(out, sizeof(out), fields) == 0 && !strcmp((char *) out, "Команда"));
  fields[0] = (unsigned char *) " ";
  assert(format_team_name(out, sizeof(out), fields) < 0);
  fields[0] = (unsigned char *) "Team"; fields[1] = (unsigned char *) "A\nB";
  assert(format_team_name(out, sizeof(out), fields) < 0);
  fields[1] = (unsigned char *) "Surname";
  assert(format_team_name(out, 5, fields) < 0);
  struct global_data global = { (unsigned char *) argv[1], 0 };
  struct state state = { &global, 6 }, reopened = { &global, 6 };
  struct contest_desc cnts = { .id = 6 };
  assert(serve_team_name_setup_required(&state, &cnts, 1) == 0);
  cnts.enable_team_name_setup = 1;
  assert(serve_team_name_setup_required(&state, &cnts, 1) == 1);
  cnts.personal = 1; assert(serve_team_name_setup_required(&state, &cnts, 1) == 0);
  cnts.personal = 0; cnts.read_only_name = 1;
  assert(serve_team_name_setup_required(&state, &cnts, 1) == 0);
  cnts.read_only_name = 0;
  assert(serve_complete_team_name_setup(&state, 1) == 0);
  assert(serve_team_name_setup_required(&reopened, &cnts, 1) == 0);
  assert(serve_team_name_setup_required(&state, &cnts, 2) == 1);
  cnts.id = 7; assert(serve_team_name_setup_required(&state, &cnts, 1) == 1);
  assert(serve_complete_team_name_setup(&state, 1) == 0);
  return 0;
}
'''
    xml_harness = r'''
#include "ejudge/contests.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
int main(int argc, char **argv) {
  assert(argc == 2);
  struct contest_desc *cnts = NULL;
  assert(contests_load_file((unsigned char *) argv[1], &cnts) >= 0 && cnts);
  assert(cnts->enable_team_name_setup);
  contests_write_header(stdout, cnts, 0);
  contests_free(cnts);
  return 0;
}
'''
    with tempfile.TemporaryDirectory(prefix='ejudge-team-name-') as name:
        root = Path(name)
        (root / 'test.c').write_text(harness)
        subprocess.run(['cc', '-D_GNU_SOURCE', '-std=c17', '-Wall', '-Wextra', '-Werror',
                        '-Wno-sign-compare', '-Wno-pointer-sign', str(root / 'test.c'), '-o', str(root / 'test')],
                       check=True, timeout=30)
        subprocess.run([str(root / 'test'), str(root)], check=True, timeout=10)
        (root / 'xml.c').write_text(xml_harness)
        subprocess.run(['cc', '-I' + str(args.source / 'include'), str(root / 'xml.c'),
                        '-Wl,--start-group', str(args.source / 'libcommon.a'), str(args.source / 'libplatform.a'),
                        '-Wl,--end-group', '-lexpat', '-lz', '-ldl', '-lm', '-o', str(root / 'xml')], check=True, timeout=30)
        path = root / 'contest.xml'
        path.write_text('<contest id="6" enable_team_name_setup="yes"><name>Fixture</name></contest>')
        result = subprocess.run([str(root / 'xml'), str(path)], capture_output=True, text=True, timeout=10)
        assert result.returncode == 0 and 'enable_team_name_setup="yes"' in result.stdout, result.stderr
        path.write_text(result.stdout + '<name>Fixture</name></contest>')
        subprocess.run([str(root / 'xml'), str(path)], check=True, capture_output=True, timeout=10)
    print('PASS: actual formatter joins 1–3 surnames, skips empty fields, validates input; completion is per user/contest and persistent; XML flag parses and round-trips')


if __name__ == '__main__':
    main()
