#!/usr/bin/env python3
# Copyright (C) 2026 Ejudge fork contributors.
# Modified by Artem Mirijanyan.
# Distributed under the GNU GPL, version 2 or any later version.

"""Exercise actual Ejudge job traversal/removal under AddressSanitizer."""

import argparse
from pathlib import Path
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--expect-uaf", action="store_true", help="verify the pinned upstream failure")
    args = parser.parse_args()
    source = (args.source / "lib/new_server_html.c").read_text()
    start = source.index("  if (job) {", source.index("\nns_loop_callback("))
    block = source[start:source.index("\n  for (eind", start)]
    framework = (args.source / "lib/server_framework.c").read_text()
    start = framework.index("void\nnsf_remove_job(")
    end = framework.index("\nstruct server_framework_job *", start)
    remove = framework[start:end]
    harness = r'''
#include <assert.h>
#include <stdlib.h>
#include <time.h>
#define ASSERT(x) assert(x)
struct contest_desc { int id; };
struct contest_extra { time_t last_access_time; };
struct ejudge_cfg { int unused; };
struct server_framework_job;
struct job_funcs {
    void (*destroy)(struct server_framework_job *);
    int (*run)(struct server_framework_job *, const struct contest_desc *, struct contest_extra *, int *, int);
};
struct server_framework_job {
    const struct job_funcs *vt;
    struct server_framework_job *prev, *next;
    int id, contest_id;
};
struct server_framework_state {
    struct server_framework_job *job_first, *job_last;
    int job_count;
};
static int visits[4];
static int destroyed;
static void destroy_job(struct server_framework_job *job) { ++destroyed; free(job); }
static int run_job(struct server_framework_job *job, const struct contest_desc *cnts,
                   struct contest_extra *extra, int *count, int maximum) {
    (void) cnts; (void) extra; (void) maximum;
    ++visits[job->id]; ++*count;
    return job->id % 2 == 0;
}
static const struct job_funcs funcs = { destroy_job, run_job };
static int contests_get(int id, const struct contest_desc **cnts) {
    (void) id; *cnts = NULL; return -1;
}
static struct contest_extra *ns_get_contest_extra(const struct contest_desc *cnts,
                                                  const struct ejudge_cfg *config) {
    (void) cnts; (void) config; return NULL;
}
'''
    harness += remove
    harness += '''
static void run_loop(struct server_framework_state *state, const struct ejudge_cfg *config) {
    enum { MAX_WORK_BATCH = 10 };
    int count = 0;
    time_t cur_time = 0;
    const struct contest_desc *cnts;
    struct contest_extra *e;
    struct server_framework_job *job = state->job_first;
'''
    harness += block + "\n}\n"
    harness += r'''
int main(void) {
    struct server_framework_state state = {0};
    for (int i = 0; i < 4; ++i) {
        struct server_framework_job *job = calloc(1, sizeof(*job));
        assert(job);
        job->vt = &funcs; job->id = i; job->prev = state.job_last;
        if (state.job_last) state.job_last->next = job;
        else state.job_first = job;
        state.job_last = job; ++state.job_count;
    }
    run_loop(&state, NULL);
    for (int i = 0; i < 4; ++i) assert(visits[i] == 1);
    assert(destroyed == 2 && state.job_count == 2);
    assert(state.job_first->id == 1 && state.job_last->id == 3);
    assert(state.job_first->next == state.job_last && state.job_last->prev == state.job_first);
    while (state.job_first) nsf_remove_job(&state, state.job_first);
    assert(destroyed == 4 && !state.job_count && !state.job_last);
    return 0;
}
'''
    with tempfile.TemporaryDirectory(prefix="ejudge-job-loop-") as temp:
        path = Path(temp)
        (path / "test.c").write_text(harness)
        subprocess.run(["cc", "-std=c17", "-g", "-O1", "-Wall", "-Wextra", "-Werror",
                        "-fsanitize=address,undefined", "-fno-omit-frame-pointer",
                        str(path / "test.c"), "-o", str(path / "test")], check=True, timeout=30)
        result = subprocess.run([str(path / "test")], capture_output=True, text=True, timeout=10)
        if args.expect_uaf:
            assert result.returncode != 0 and "heap-use-after-free" in result.stderr, result.stderr
            print("PASS: pinned upstream reproduces job traversal heap-use-after-free")
        else:
            assert result.returncode == 0, result.stderr
            print("PASS: actual job loop safely completes/removes jobs and visits the remaining queue under ASan/UBSan")


if __name__ == "__main__":
    main()
