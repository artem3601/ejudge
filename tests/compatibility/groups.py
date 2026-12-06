#!/usr/bin/env python3
# Copyright (C) 2026 Ejudge fork contributors.
# Modified by Artem Mirijanyan.
# Distributed under the GNU GPL, version 2 or any later version.

"""Check real runlog subgroup merging without changing the judging engine."""

import argparse
from pathlib import Path
import subprocess
import tempfile


TEST = r'''
#include <assert.h>
#include <stdio.h>
int main(void)
{
  int first[] = {2, 30, ~0}, second[] = {2, 0, ~70};
  int score[8] = {0}, reverse[8] = {0}, count = 0, reverse_count = 0;
  group_scores_merge_1(&count, score, first);
  assert(count == 2 && score[0] == 30 && score[1] == ~0);
  group_scores_merge_1(&count, score, second);
  assert(count == 2 && score[0] == 30 && score[1] == ~70);
  assert(group_scores_calc(count, score, 0) == 100);
  assert(group_scores_calc(count, score, 1) == 30);
  group_scores_merge_1(&reverse_count, reverse, second);
  group_scores_merge_1(&reverse_count, reverse, first);
  group_scores_merge_1(&count, score, first);
  group_scores_merge_1(&count, score, second);
  assert(count == reverse_count);
  for (int i = 0; i < count; ++i) assert(score[i] == reverse[i]);
  int extra[] = {3, 10, 70, 5};
  group_scores_merge_1(&count, score, extra);
  assert(count == 3 && score[1] == ~70 && score[2] == 5);
  assert(group_scores_calc(count, score, 0) == 105);
  assert(group_scores_calc(count, score, 1) == 35);
  int larger_hidden[] = {3, 20, ~80, ~10};
  group_scores_merge_1(&count, score, larger_hidden);
  assert(score[0] == 30 && score[1] == ~80 && score[2] == ~10);
  assert(group_scores_calc(count, score, 0) == 120);
  assert(group_scores_calc(count, score, 1) == 30);
  int empty[] = {0};
  group_scores_merge_1(&count, score, empty);
  group_scores_merge_1(&count, score, NULL);
  assert(count == 3 && group_scores_calc(count, score, 0) == 120);
  assert(group_scores_calc(0, score, 1) == 0);
  puts("PASS: real subgroup merge, partial runs, order/idempotence, hidden scores, count growth and participant/jury totals");
}
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    args = parser.parse_args()
    text = (args.source / 'lib/runlog.c').read_text()
    start = text.index('void\ngroup_scores_merge_1(')
    end = text.index('\nint\nrun_change_review_status(', start)
    with tempfile.TemporaryDirectory(prefix='ejudge-group-regression-') as name:
        root = Path(name)
        (root / 'fixture.c').write_text('#include <stddef.h>\n' + text[start:end] + TEST)
        subprocess.run(['cc', '-std=gnu17', '-Wall', '-Wextra', '-Werror', str(root / 'fixture.c'), '-o', str(root / 'fixture')], check=True)
        subprocess.run([str(root / 'fixture')], check=True, timeout=5)


if __name__ == '__main__':
    main()
