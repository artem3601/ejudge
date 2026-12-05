#!/usr/bin/env python3
# Copyright (C) 2026 Ejudge fork contributors.
# Modified by Artem Mirijanyan.
# Distributed under the GNU GPL, version 2 or any later version.

"""Exercise the actual bounded clarification notification selector."""

import json
from pathlib import Path
import subprocess
import tempfile


source = Path('ejudge/lib/new_server_html.c').read_text()
begin = source.index('static void\ndo_json_user_notifications(')
end = source.index('\nstatic void\ndo_json_user_state_internal(', begin)
function = source[begin:end]
fixture = r'''
#include <stdio.h>
#include <time.h>
struct clar_entry_v2 { int id, from, to, hide_flag; };
struct section_global_data { int disable_clars; };
struct fixture { struct clar_entry_v2 records[300]; int total, reads; };
struct serve_state { struct fixture *clarlog_state; struct section_global_data *global; };
typedef struct serve_state *serve_state_t;
static int clar_get_total(struct fixture *f) { return f->total; }
static int clar_get_record(struct fixture *f, int id, struct clar_entry_v2 *entry)
{
  ++f->reads;
  *entry = f->records[id];
  return entry->id == -2 ? -1 : 0;
}
'''
main = r'''
int main(void)
{
  struct fixture f = { .records = {
    {0, 0, 0, 0}, {1, 0, 7, 0}, {2, 0, 8, 0}, {3, 7, 0, 0},
    {4, 8, 0, 0}, {5, 0, 0, 1}, {-1, 0, 0, 0}, {-2, 0, 0, 0}
  }, .total = 8 };
  struct section_global_data global = {0};
  struct serve_state state = { &f, &global };
  int cursors[] = {-1, 0, 0, 8, 99, 0};
  for (int i = 0; i < 6; ++i) {
    f.reads = 0;
    global.disable_clars = i == 5;
    printf("{\"reads_expected\":%d", i == 1 || i == 2 ? 8 : 0);
    do_json_user_notifications(stdout, &state, 7, i == 2 ? 1 : 0, cursors[i]);
    printf(",\"reads\":%d}\n", f.reads);
  }
  global.disable_clars = 0;
  f.total = 300;
  for (int i = 0; i < f.total; ++i) f.records[i] = (struct clar_entry_v2) {i, 0, 7, 0};
  for (int cursor = 0; cursor < f.total; cursor += 128) {
    f.reads = 0;
    printf("{\"reads_expected\":%d", f.total - cursor > 128 ? 128 : f.total - cursor);
    do_json_user_notifications(stdout, &state, 7, 1, cursor);
    printf(",\"reads\":%d}\n", f.reads);
  }
}
'''
with tempfile.TemporaryDirectory(prefix='ejudge-notifications-') as name:
    root = Path(name)
    (root / 'fixture.c').write_text(fixture + function + main)
    subprocess.run(['cc', '-std=gnu17', '-Wall', '-Wextra', '-Werror', str(root / 'fixture.c'), '-o', str(root / 'fixture')], check=True)
    results = [json.loads(line) for line in subprocess.check_output([str(root / 'fixture')], text=True).splitlines()]
for result in results:
    assert result['reads'] == result['reads_expected'], result
expected = [(8, 0, 0), (8, 1, 1), (8, 1, 2), (8, 0, 0), (8, 0, 0), (8, 0, 0),
            (128, 128, 0), (256, 128, 0), (300, 44, 0)]
assert len(results) == len(expected)
for result, (cursor, messages, announcements) in zip(results, expected):
    assert result['notifications'] == dict(cursor=cursor, messages=messages, announcements=announcements), result
print('PASS: actual notification selector; recipient/start visibility, baseline, disabled clars and bounded cursor batches')
