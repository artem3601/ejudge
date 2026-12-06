/* -*- mode: c -*- */
/* Copyright (C) 2026 Ejudge fork contributors. */
/* Modified by Artem Mirijanyan. */
/* Distributed under the GNU GPL, version 2 or any later version. */

#include "ejudge/config.h"
#include "ejudge/jplag.h"
#include "ejudge/new-server.h"
#include "ejudge/new_server_proto.h"
#include "ejudge/new_server_pi.h"
#include "ejudge/server_framework.h"
#include "ejudge/http_request.h"
#include "ejudge/serve_state.h"
#include "ejudge/prepare.h"
#include "ejudge/runlog.h"
#include "ejudge/contests.h"
#include "ejudge/ejudge_cfg.h"
#include "ejudge/teamdb.h"
#include "ejudge/opcaps.h"
#include "ejudge/random.h"
#include "ejudge/ulid.h"
#include "ejudge/fileutl.h"
#include "ejudge/cJSON.h"
#include "ejudge/filter_eval.h"
#include "ejudge/xalloc.h"

#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stdlib.h>
#include <stdarg.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/stat.h>
#include <sys/time.h>
#include <sys/wait.h>
#include <unistd.h>

enum
{
  JPLAG_SCAN, JPLAG_BEST, JPLAG_GROUP, JPLAG_COPY, JPLAG_QUEUED, JPLAG_RUNNING, JPLAG_DONE,
};

struct jplag_run
{
  struct run_entry re;
  int group;
};

struct jplag_group
{
  int problem_id;
  int source_lang_id;
  const unsigned char *language;
  int count;
};

struct jplag_job
{
  struct server_framework_job b;
  const struct ejudge_cfg *config;
  struct jplag_limits limits;
  unsigned char id[27];
  unsigned char path[PATH_MAX];
  unsigned char *problems, *languages, *run_mask, *base_code, *best_mask;
  unsigned char **modules;
  size_t run_mask_size, base_code_size, input_size;
  int best_only, include_hidden, threshold, minimum_tokens;
  int stage, cursor, run_total, max_prob, max_lang;
  int run_u, run_a;
  struct jplag_run *runs;
  int *users, user_u;
  struct jplag_group *groups;
  int group_u;
  int job_fd;
  pid_t pid;
  cJSON *state;
  struct filter_tree_mem *filter_mem, *eval_mem;
  struct filter_tree *filter;
  unsigned char filter_error[1024];
};

static void
jplag_filter_error(void *data, const unsigned char *format, ...)
{
  struct jplag_job *job = data;
  va_list args;
  va_start(args, format);
  vsnprintf((char *) job->filter_error, sizeof(job->filter_error), (const char *) format, args);
  va_end(args);
  ++filter_expr_nerrs;
}

static void
jplag_set_string(cJSON *object, const char *name, const unsigned char *value)
{
  cJSON_DeleteItemFromObject(object, name);
  cJSON_AddStringToObject(object, name, (const char *) value);
}

static unsigned long long
jplag_process_start(int pid)
{
  char path[64], text[4096];
  snprintf(path, sizeof(path), "/proc/%d/stat", pid);
  FILE *f = fopen(path, "r");
  if (!f) return 0;
  char *result = fgets(text, sizeof(text), f);
  fclose(f);
  if (!result) return 0;
  char *p = strrchr(text, ')');
  if (!p) return 0;
  ++p;
  for (int field = 3; field < 22; ++field) {
    while (*p == ' ') ++p;
    if (!*p) return 0;
    while (*p && *p != ' ') ++p;
  }
  errno = 0;
  char *end = NULL;
  unsigned long long value = strtoull(p, &end, 10);
  return !errno && end != p ? value : 0;
}

int
ns_jplag_owner_alive(cJSON *state)
{
  cJSON *pid = cJSON_GetObjectItem(state, "owner_pid");
  cJSON *start = cJSON_GetObjectItem(state, "owner_start");
  if (!pid || pid->type != cJSON_Number || pid->valueint <= 0
      || !start || start->type != cJSON_String || !start->valuestring) return 0;
  errno = 0;
  char *end = NULL;
  unsigned long long value = strtoull(start->valuestring, &end, 10);
  return !errno && end != start->valuestring && !*end && value
    && jplag_process_start(pid->valueint) == value;
}

static int
jplag_save_state(struct jplag_job *job, const char *state, const char *message)
{
  jplag_set_string(job->state, "state", (const unsigned char *) state);
  jplag_set_string(job->state, "message", (const unsigned char *) (message ? message : ""));
  cJSON_DeleteItemFromObject(job->state, "owner_pid");
  cJSON_AddNumberToObject(job->state, "owner_pid", getpid());
  unsigned long long start = jplag_process_start(getpid());
  if (!start) return -1;
  unsigned char start_text[32];
  snprintf((char *) start_text, sizeof(start_text), "%llu", start);
  jplag_set_string(job->state, "owner_start", start_text);
  int lock = jplag_lock_job(job->job_fd);
  if (lock < 0) return -1;
  int result = jplag_write_json(job->job_fd, (const unsigned char *) "state.json", job->state);
  close(lock);
  return result;
}

static int
jplag_job_failed(struct jplag_job *job, const char *message)
{
  jplag_save_state(job, "failed", message);
  job->stage = JPLAG_DONE;
  return 1;
}

static int
jplag_int_compare(const void *p1, const void *p2)
{
  int a = *(const int *) p1, b = *(const int *) p2;
  return (a > b) - (a < b);
}

static const unsigned char *
jplag_source_suffix(const unsigned char *language)
{
  return jplag_module_suffix(language);
}

static void
jplag_job_destroy(struct server_framework_job *base)
{
  struct jplag_job *job = (struct jplag_job *) base;
  if (job->job_fd >= 0) close(job->job_fd);
  xfree(job->b.title);
  xfree(job->problems);
  xfree(job->languages);
  if (job->modules) {
    for (int i = 0; i <= job->max_lang; ++i) xfree(job->modules[i]);
    xfree(job->modules);
  }
  xfree(job->run_mask);
  xfree(job->base_code);
  xfree(job->best_mask);
  xfree(job->runs);
  xfree(job->users);
  xfree(job->groups);
  cJSON_Delete(job->state);
  if (job->filter_mem) filter_tree_delete(job->filter_mem);
  if (job->eval_mem) filter_tree_delete(job->eval_mem);
  xfree(job);
}

static int
jplag_copy_run(struct jplag_job *job, serve_state_t cs, struct jplag_run *run)
{
  struct jplag_group *group = &job->groups[run->group];
  if (group->count < 2) return 0;
  struct run_entry current;
  if (run_get_entry(cs->runlog_state, run->re.run_id, &current) < 0
      || current.user_id != run->re.user_id || current.prob_id != run->re.prob_id
      || current.lang_id != run->re.lang_id || current.size != run->re.size
      || current.sha256_flag != run->re.sha256_flag
      || memcmp(&current.run_uuid, &run->re.run_uuid, sizeof(current.run_uuid))
      || memcmp(&current.h, &run->re.h, current.sha256_flag ? 32 : 20)) return -1;
  unsigned char source[PATH_MAX], directory[64], name[64], file_name[64];
  snprintf((char *) directory, sizeof(directory), "work_%d", run->group);
  int work_fd = openat(job->job_fd, (const char *) directory, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
  if (work_fd < 0) return -1;
  int input_fd = openat(work_fd, "input", O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
  close(work_fd);
  if (input_fd < 0) return -1;
  jplag_submission_name(name, sizeof(name), run->re.run_id);
  int result = -1;
  if (mkdirat(input_fd, (const char *) name, 0700) < 0) goto cleanup;
  int run_fd = openat(input_fd, (const char *) name, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
  if (run_fd < 0) goto cleanup;
  int flags = serve_make_source_read_path(cs, source, sizeof(source), &run->re);
  const unsigned char *suffix = jplag_source_suffix(group->language);
  snprintf((char *) file_name, sizeof(file_name), "main%s", suffix);
  size_t size = 0;
  if (flags >= 0 && job->input_size < job->limits.input_size
      && jplag_copy_source(source, flags, run_fd, file_name,
                            job->limits.input_size - job->input_size, &size) == 0) {
    job->input_size += size;
    result = 0;
  }
  close(run_fd);
cleanup:
  close(input_fd);
  return result;
}

static int
jplag_prepare_groups(struct jplag_job *job)
{
  cJSON *plan = cJSON_CreateObject(), *groups = cJSON_CreateArray();
  cJSON_AddNumberToObject(plan, "contest_id", job->b.contest_id);
  cJSON_AddItemToObject(plan, "groups", groups);
  int usable = 0, result = -1;
  for (int i = 0; i < job->group_u; ++i) {
    struct jplag_group *group = &job->groups[i];
    cJSON *entry = cJSON_CreateObject(), *runs = cJSON_CreateArray();
    cJSON_AddItemToArray(groups, entry);
    cJSON_AddNumberToObject(entry, "problem_id", group->problem_id);
    cJSON_AddStringToObject(entry, "language", (const char *) group->language);
    cJSON_AddNumberToObject(entry, "source_lang_id", group->source_lang_id);
    cJSON_AddNumberToObject(entry, "run_count", group->count);
    cJSON_AddItemToObject(entry, "runs", runs);
    for (int k = 0; k < job->run_u; ++k) {
      if (job->runs[k].group != i) continue;
      const struct run_entry *re = &job->runs[k].re;
      cJSON *item = cJSON_CreateObject();
      cJSON_AddNumberToObject(item, "run_id", re->run_id);
      cJSON_AddNumberToObject(item, "user_id", re->user_id);
      cJSON_AddNumberToObject(item, "lang_id", re->lang_id);
      cJSON_AddNumberToObject(item, "status", re->status);
      cJSON_AddNumberToObject(item, "score", re->score);
      cJSON_AddItemToArray(runs, item);
    }
    if (group->count < 2) continue;
    if (job->base_code_size > job->limits.input_size - job->input_size) goto cleanup;
    ++usable;
    unsigned char name[64];
    snprintf((char *) name, sizeof(name), "work_%d", i);
    if (mkdirat(job->job_fd, (const char *) name, 0700) < 0) goto cleanup;
    int fd = openat(job->job_fd, (const char *) name, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    if (fd < 0) goto cleanup;
    int status = mkdirat(fd, "input", 0700);
    if (status == 0 && job->base_code_size) {
      status = mkdirat(fd, "base", 0700);
      if (!status) {
        int base_fd = openat(fd, "base", O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
        if (base_fd < 0) status = -1;
        else {
          snprintf((char *) name, sizeof(name), "template%s", jplag_source_suffix(group->language));
          int output = openat(base_fd, (const char *) name, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
          if (output < 0) status = -1;
          else {
            size_t written = 0;
            while (written < job->base_code_size) {
              ssize_t count = write(output, job->base_code + written, job->base_code_size - written);
              if (count < 0 && errno == EINTR) continue;
              if (count <= 0) { status = -1; break; }
              written += count;
            }
            close(output);
            if (job->base_code_size > job->limits.input_size - job->input_size) status = -1;
            else job->input_size += job->base_code_size;
          }
          close(base_fd);
        }
      }
    }
    close(fd);
    if (status < 0) goto cleanup;
  }
  if (!usable) goto cleanup;
  int lock = jplag_lock_job(job->job_fd);
  if (lock < 0) goto cleanup;
  result = jplag_write_json(job->job_fd, (const unsigned char *) "plan.json", plan);
  close(lock);
cleanup:
  cJSON_Delete(plan);
  return result;
}

static int
jplag_acquire_slot(struct jplag_job *job)
{
  int store = jplag_open_store(job->config->var_dir);
  if (store < 0) return -1;
  int result = -2;
  for (int i = 0; i < job->limits.parallelism; ++i) {
    unsigned char name[27];
    snprintf((char *) name, sizeof(name), "00000000000000000000000%03d", i);
    int fd = jplag_open_job(store, name, 1);
    if (fd < 0 && errno == EEXIST) fd = jplag_open_job(store, name, 0);
    if (fd < 0) { result = -1; break; }
    int lock = jplag_lock_job(fd);
    int saved_errno = errno;
    close(fd);
    if (lock >= 0) { result = lock; break; }
    if (saved_errno != EAGAIN && saved_errno != EWOULDBLOCK) { result = -1; break; }
  }
  close(store);
  return result;
}

static void
jplag_child(struct jplag_job *job, int slot)
{
  prctl(PR_SET_NAME, "ej-jplag", 0, 0, 0);
  DIR *fds = opendir("/proc/self/fd");
  if (!fds) _exit(1);
  struct dirent *entry;
  while ((entry = readdir(fds))) {
    char *end = NULL;
    long fd = strtol(entry->d_name, &end, 10);
    if (*end || end == entry->d_name || fd < 3 || fd > INT_MAX
        || fd == dirfd(fds) || fd == slot || fd == job->job_fd) continue;
    close(fd);
  }
  closedir(fds);
  int null_fd = open("/dev/null", O_RDWR);
  if (null_fd < 0) _exit(1);
  for (int i = 0; i < 3; ++i) if (dup2(null_fd, i) < 0) _exit(1);
  if (null_fd > 2) close(null_fd);
  if (jplag_save_state(job, "running", NULL) < 0) _exit(1);
  size_t total = 0;
  cJSON *reports = cJSON_CreateArray(), *errors = cJSON_CreateArray();
  cJSON_AddItemToObject(job->state, "reports", reports);
  cJSON_AddItemToObject(job->state, "errors", errors);
  for (int i = 0; i < job->group_u; ++i) {
    if (job->groups[i].count < 2) continue;
    unsigned char work[PATH_MAX], path[PATH_MAX];
    int length = snprintf((char *) work, sizeof(work), "%s/work_%d", job->path, i);
    if (length < 0 || length >= sizeof(work) || total >= job->limits.report_size - 1024) goto failed;
    struct ejudge_cfg config = *job->config;
    config.jplag_max_report_size = job->limits.report_size - total;
    snprintf((char *) path, sizeof(path), "%s/worker.log", work);
    FILE *log = fopen((const char *) path, "wx");
    int analysis_result = jplag_run_analysis_2(&config, work, job->groups[i].language,
                            job->threshold, job->minimum_tokens, job->base_code_size > 0, log);
    if (log) fclose(log);
    if (analysis_result < 0) {
      unsigned char diagnostic[8192];
      const char *reason = "execution_failed";
      if (jplag_read_log_tail(job->job_fd, i, 0, diagnostic, sizeof(diagnostic)) >= 0
          && strstr((const char *) diagnostic, "Not enough valid submissions")) {
        reason = strstr((const char *) diagnostic, "below the minimum match length") ? "too_short" : "invalid_sources";
      }
      cJSON *error = cJSON_CreateObject();
      cJSON_AddNumberToObject(error, "group", i);
      cJSON_AddNumberToObject(error, "problem_id", job->groups[i].problem_id);
      cJSON_AddStringToObject(error, "language", (const char *) job->groups[i].language);
      cJSON_AddStringToObject(error, "reason", reason);
      cJSON_AddItemToArray(errors, error);
      if (jplag_save_state(job, "running", NULL) < 0) goto failed;
      continue;
    }
    length = snprintf((char *) path, sizeof(path), "%s/report.jplag", work);
    struct stat stb;
    if (length < 0 || length >= sizeof(path) || lstat((const char *) path, &stb) < 0
        || stb.st_size <= 0 || (size_t) stb.st_size > job->limits.report_size - total) goto failed;
    total += stb.st_size;
    cJSON *report = cJSON_CreateObject();
    cJSON_AddNumberToObject(report, "group", i);
    cJSON_AddNumberToObject(report, "problem_id", job->groups[i].problem_id);
    cJSON_AddStringToObject(report, "language", (const char *) job->groups[i].language);
    cJSON_AddNumberToObject(report, "source_lang_id", job->groups[i].source_lang_id);
    cJSON_AddNumberToObject(report, "size", stb.st_size);
    cJSON_AddItemToArray(reports, report);
    length = snprintf((char *) path, sizeof(path), "%s/input", work);
    if (length > 0 && length < sizeof(path)) remove_directory_recursively(path, 0);
    if (job->base_code_size) {
      length = snprintf((char *) path, sizeof(path), "%s/base", work);
      if (length > 0 && length < sizeof(path)) remove_directory_recursively(path, 0);
    }
    if (jplag_save_state(job, "running", NULL) < 0) goto failed;
  }
  int report_count = cJSON_GetArraySize(reports), error_count = cJSON_GetArraySize(errors);
  if (!report_count) {
    jplag_save_state(job, "failed", "No report could be created. See the explanation for each selected group below.");
    close(slot);
    _exit(1);
  }
  if (jplag_save_state(job, error_count ? "partial" : "finished",
                       error_count ? "Some groups could not be analyzed. Completed reports are available below." : NULL) < 0) goto failed;
  close(slot);
  _exit(0);
failed:
  jplag_save_state(job, "failed", "Antiplagiat did not complete analysis; see the job files for diagnostics");
  close(slot);
  _exit(1);
}

static int
jplag_job_run(struct server_framework_job *base, const struct contest_desc *cnts,
              struct contest_extra *extra, int *tick, int maximum)
{
  struct jplag_job *job = (struct jplag_job *) base;
  serve_state_t cs = extra->serve_state;
  ++*tick;
  if (job->stage == JPLAG_SCAN) {
    struct filter_env env = { .teamdb_state = cs->teamdb_state, .serve_state = cs, .mem = job->eval_mem,
      .maxlang = cs->max_lang, .langs = (const struct section_language_data * const *) cs->langs,
      .maxprob = cs->max_prob, .probs = (const struct section_problem_data * const *) cs->probs,
      .rbegin = run_get_first(cs->runlog_state), .rtotal = job->run_total,
      .rentries = run_get_entries_ptr(cs->runlog_state), .cur_time = job->b.start_time,
      .cur_time_us = (long long) job->b.start_time * 1000000 };
    run_get_header(cs->runlog_state, &env.rhead);
    while (job->cursor < job->run_total) {
      struct run_entry re;
      int id = job->cursor++;
      if (run_get_entry(cs->runlog_state, id, &re) >= 0 && run_is_valid_status(re.status) && (re.status < RUN_PSEUDO_FIRST || re.status > RUN_PSEUDO_LAST)
          && !re.is_vcs && (job->include_hidden || !re.is_hidden)
          && re.prob_id > 0 && re.prob_id <= cs->max_prob && re.prob_id <= job->max_prob && cs->probs[re.prob_id]
          && job->problems[re.prob_id] && re.lang_id > 0 && re.lang_id <= cs->max_lang && re.lang_id <= job->max_lang
          && cs->langs[re.lang_id] && job->languages[re.lang_id]
          && cs->langs[re.lang_id]->binary <= 0
          && job->modules[re.lang_id]
          && (!job->run_mask || ((size_t) id / 8 < job->run_mask_size && (job->run_mask[id / 8] & (1U << (id % 8)))))) {
        if (job->filter) {
          env.rid = id;
          int selected = filter_tree_bool_eval(&env, job->filter);
          if (selected < 0) return jplag_job_failed(job, "The filter expression could not be evaluated. Check the filter on the Main page.");
          if (!selected) {
            if (++*tick >= maximum) return 0;
            continue;
          }
        }
        if ((size_t) job->run_u >= job->limits.input_size / 1024)
          return jplag_job_failed(job, "Selected submissions exceed the input/metadata budget");
        if (job->run_u == job->run_a) {
          job->run_a = job->run_a ? job->run_a * 2 : 64;
          job->runs = xrealloc(job->runs, job->run_a * sizeof(job->runs[0]));
        }
        job->runs[job->run_u++] = (struct jplag_run) { .re = re, .group = -1 };
      }
      if (++*tick >= maximum) return 0;
    }
    if (!job->run_u) return jplag_job_failed(job, "No matching source submissions");
    if (job->best_only) {
      job->users = xmalloc(job->run_u * sizeof(job->users[0]));
      for (int i = 0; i < job->run_u; ++i) job->users[i] = job->runs[i].re.user_id;
      qsort(job->users, job->run_u, sizeof(job->users[0]), jplag_int_compare);
      for (int i = 0; i < job->run_u; ++i) {
        if (!i || job->users[i] != job->users[i - 1]) job->users[job->user_u++] = job->users[i];
      }
      job->best_mask = xcalloc(((size_t) job->run_total + 7) / 8, 1);
      job->stage = JPLAG_BEST;
    } else job->stage = JPLAG_GROUP;
    job->cursor = 0;
  } else if (job->stage == JPLAG_BEST) {
    if (job->cursor < job->user_u) {
      int user = job->users[job->cursor++];
      struct serve_state view = *cs;
      view.online_view_judge_score = 1;
      UserProblemInfo *info = xcalloc(cs->max_prob + 1, sizeof(info[0]));
      for (int i = 0; i <= cs->max_prob; ++i) info[i].best_run = -1;
      time_t start = cs->global->is_virtual ? run_get_virtual_start_time(cs->runlog_state, user) : run_get_start_time(cs->runlog_state);
      time_t stop = run_get_stop_time(cs->runlog_state, user, cs->current_time);
      ns_get_user_problems_summary(&view, user, teamdb_get_login(cs->teamdb_state, user),
                                   0, start, stop, job->b.start_time, NULL, info);
      for (int i = 1; i <= cs->max_prob && i <= job->max_prob; ++i) {
        int run = info[i].best_run;
        if (job->problems[i] && run >= 0 && run < job->run_total) job->best_mask[run / 8] |= 1U << (run % 8);
      }
      xfree(info);
      *tick = maximum;
      return 0;
    }
    job->stage = JPLAG_GROUP;
    job->cursor = 0;
  } else if (job->stage == JPLAG_GROUP) {
    while (job->cursor < job->run_u) {
      struct jplag_run *run = &job->runs[job->cursor++];
      if (!job->best_only || (job->best_mask[run->re.run_id / 8] & (1U << (run->re.run_id % 8)))) {
        const unsigned char *language = job->modules[run->re.lang_id];
        int source_lang_id = !strcmp((const char *) language, "text") ? run->re.lang_id : 0;
        int i;
        for (i = 0; i < job->group_u; ++i)
          if (job->groups[i].problem_id == run->re.prob_id && job->groups[i].source_lang_id == source_lang_id
              && !strcmp((const char *) job->groups[i].language, (const char *) language)) break;
        if (i == job->group_u) {
          job->groups = xrealloc(job->groups, (++job->group_u) * sizeof(job->groups[0]));
          job->groups[i] = (struct jplag_group) { .problem_id = run->re.prob_id, .language = language, .source_lang_id = source_lang_id };
        }
        run->group = i;
        ++job->groups[i].count;
      }
      if (++*tick >= maximum) return 0;
    }
    if (jplag_prepare_groups(job) < 0) return jplag_job_failed(job, "No analyzable group with two submissions, or snapshot preparation failed");
    job->stage = JPLAG_COPY;
    job->cursor = 0;
  } else if (job->stage == JPLAG_COPY) {
    while (job->cursor < job->run_u) {
      struct jplag_run *run = &job->runs[job->cursor++];
      if (run->group >= 0 && jplag_copy_run(job, cs, run) < 0)
        return jplag_job_failed(job, "Source changed, is unavailable, or exceeds the snapshot budget");
      if (++*tick >= maximum) return 0;
    }
    if (jplag_save_state(job, "queued", NULL) < 0) return jplag_job_failed(job, "Cannot save queue state");
    job->stage = JPLAG_QUEUED;
  } else if (job->stage == JPLAG_QUEUED) {
    int slot = jplag_acquire_slot(job);
    if (slot == -2) return 0;
    if (slot < 0) return jplag_job_failed(job, "Cannot acquire an analysis slot");
    pid_t pid = fork();
    if (!pid) jplag_child(job, slot);
    close(slot);
    if (pid < 0) return jplag_job_failed(job, "Cannot start analysis process");
    job->pid = pid;
    job->stage = JPLAG_RUNNING;
  } else if (job->stage == JPLAG_RUNNING) {
    int status;
    pid_t result = waitpid(job->pid, &status, WNOHANG);
    if (!result || (result < 0 && errno == EINTR)) return 0;
    if (result < 0 || !WIFEXITED(status) || WEXITSTATUS(status)) {
      cJSON *state = jplag_read_json(job->job_fd, (const unsigned char *) "state.json");
      if (state) { cJSON_Delete(job->state); job->state = state; }
      cJSON *saved = cJSON_GetObjectItem(job->state, "state");
      if (saved && saved->type == cJSON_String && saved->valuestring && !strcmp(saved->valuestring, "failed")) return 1;
      return jplag_job_failed(job, "Analysis process did not finish successfully");
    }
    return 1;
  }
  (void) cnts;
  return job->stage == JPLAG_DONE;
}

static unsigned char *
jplag_job_status(struct server_framework_job *base)
{
  struct jplag_job *job = (struct jplag_job *) base;
  static const char * const stages[] = { "selecting submissions", "selecting best submissions", "grouping", "copying sources", "queued", "running", "finished" };
  return (unsigned char *) xstrdup(stages[job->stage]);
}

static const struct server_framework_job_funcs jplag_job_funcs =
{
  jplag_job_destroy, jplag_job_run, jplag_job_status,
};

int
ns_jplag_enqueue(struct http_request_info *phr, const struct contest_desc *cnts,
                 struct contest_extra *extra, const struct jplag_selection *selection, unsigned char id[27])
{
  serve_state_t cs = extra->serve_state;
  struct jplag_limits limits;
  if (phr->role != USER_ROLE_ADMIN || opcaps_check(phr->caps, OPCAP_DUMP_RUNS) < 0) return -NEW_SRV_ERR_PERMISSION_DENIED;
  if (jplag_get_limits(phr->config, &limits) != 0 || !phr->config->var_dir) return -NEW_SRV_ERR_SERVICE_NOT_AVAILABLE;
  if (!selection || !selection->problems || !selection->languages || selection->threshold < 0
      || selection->threshold > 100 || selection->base_code_size > limits.input_size
      || selection->minimum_tokens < 0 || selection->minimum_tokens > 1000
      || (selection->base_code_size && !selection->base_code)) return -NEW_SRV_ERR_INV_PARAM;
  int count = 0;
  for (struct server_framework_job *job = nsf_get_first_job(phr->fw_state); job; job = job->next)
    if (job->vt == &jplag_job_funcs) ++count;
  if (count >= 16) return -NEW_SRV_ERR_RATE_EXCEEDED;
  int store = jplag_open_store(cs->global->var_dir);
  if (store < 0) return -NEW_SRV_ERR_OPERATION_FAILED;
  unsigned char bytes[16];
  struct timeval now;
  gettimeofday(&now, NULL);
  unsigned long long stamp = (unsigned long long) now.tv_sec * 1000 + now.tv_usec / 1000;
  random_init();
  random_bytes(bytes, sizeof(bytes));
  for (int i = 5; i >= 0; --i) { bytes[i] = stamp & 255; stamp >>= 8; }
  ulid_marshall(id, bytes);
  int fd = jplag_open_job(store, id, 1);
  close(store);
  if (fd < 0) return -NEW_SRV_ERR_OPERATION_FAILED;
  struct jplag_job *job = xcalloc(1, sizeof(*job));
  job->b.vt = &jplag_job_funcs;
  job->b.contest_id = cnts->id;
  job->b.start_time = time(NULL);
  job->b.title = (unsigned char *) xstrdup("Antiplagiat");
  job->config = phr->config;
  job->limits = limits;
  memcpy(job->id, id, 27);
  job->job_fd = fd;
  int length = snprintf((char *) job->path, sizeof(job->path), "%s/jplag/%s", cs->global->var_dir, id);
  if (length < 0 || length >= sizeof(job->path)) { jplag_job_destroy(&job->b); return -NEW_SRV_ERR_OPERATION_FAILED; }
  job->max_prob = cs->max_prob;
  job->max_lang = cs->max_lang;
  job->problems = xmalloc(cs->max_prob + 1);
  memcpy(job->problems, selection->problems, cs->max_prob + 1);
  job->languages = xmalloc(cs->max_lang + 1);
  memcpy(job->languages, selection->languages, cs->max_lang + 1);
  job->modules = xcalloc(cs->max_lang + 1, sizeof(job->modules[0]));
  for (int i = 1; i <= cs->max_lang; ++i) if (cs->langs[i] && job->languages[i]) {
    const unsigned char *module = selection->modules ? selection->modules[i] : NULL;
    if (!module) module = jplag_language_name(cs->langs[i]->short_name);
    if (jplag_module_suffix(module)) job->modules[i] = (unsigned char *) xstrdup((const char *) module);
  }
  job->run_mask_size = selection->run_mask_size;
  if (selection->run_mask) {
    job->run_mask = xmalloc(job->run_mask_size);
    memcpy(job->run_mask, selection->run_mask, job->run_mask_size);
  }
  job->base_code_size = selection->base_code_size;
  if (job->base_code_size) {
    job->base_code = xmalloc(job->base_code_size);
    memcpy(job->base_code, selection->base_code, job->base_code_size);
  }
  job->best_only = selection->best_only;
  job->include_hidden = selection->include_hidden;
  job->threshold = selection->threshold;
  job->minimum_tokens = selection->minimum_tokens;
  job->run_total = run_get_total(cs->runlog_state);
  job->state = cJSON_CreateObject();
  cJSON_AddNumberToObject(job->state, "version", 1);
  cJSON_AddStringToObject(job->state, "job_id", (const char *) id);
  cJSON_AddNumberToObject(job->state, "contest_id", cnts->id);
  cJSON_AddNumberToObject(job->state, "user_id", phr->user_id);
  cJSON_AddNumberToObject(job->state, "created", job->b.start_time);
  cJSON_AddNumberToObject(job->state, "threshold", job->threshold);
  cJSON_AddNumberToObject(job->state, "minimum_tokens", job->minimum_tokens);
  cJSON_AddBoolToObject(job->state, "best_only", job->best_only);
  if (selection->filter_expr && *selection->filter_expr) {
    cJSON_AddStringToObject(job->state, "filter_expr", (const char *) selection->filter_expr);
    job->filter_mem = filter_tree_new();
    filter_expr_set_string(selection->filter_expr, job->filter_mem, jplag_filter_error, job);
    filter_expr_init_parser(job->filter_mem, jplag_filter_error, job);
    int parsed = filter_expr_parse();
    if (parsed || filter_expr_nerrs || !filter_expr_lval || filter_expr_lval->type != FILTER_TYPE_BOOL) {
      jplag_save_state(job, "failed", job->filter_error[0] ? (const char *) job->filter_error : "A boolean filter expression is required, as on the Main page.");
      jplag_job_destroy(&job->b);
      return 0;
    }
    job->filter = filter_expr_lval;
    job->eval_mem = filter_tree_new();
  }
  if (jplag_save_state(job, "preparing", NULL) < 0) {
    jplag_job_destroy(&job->b);
    return -NEW_SRV_ERR_OPERATION_FAILED;
  }
  nsf_add_job(phr->fw_state, &job->b);
  return 0;
}
