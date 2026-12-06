/* Copyright (C) 2026 Ejudge fork contributors. */
/* Modified by Artem Mirijanyan. */
/* Distributed under the GNU GPL, version 2 or any later version. */

#ifndef __JPLAG_H__
#define __JPLAG_H__

#include <stddef.h>
#include <stdio.h>

struct ejudge_cfg;
struct cJSON;
struct http_request_info;
struct contest_desc;
struct contest_extra;

struct jplag_selection
{
  const unsigned char *problems;
  const unsigned char *languages;
  const unsigned char * const *modules;
  const unsigned char *run_mask;
  size_t run_mask_size;
  const unsigned char *base_code;
  size_t base_code_size;
  int best_only;
  int include_hidden;
  int threshold;
  int minimum_tokens;
  const unsigned char *filter_expr;
};

int ns_jplag_enqueue(struct http_request_info *, const struct contest_desc *,
                     struct contest_extra *, const struct jplag_selection *, unsigned char job_id[27]);

struct jplag_limits
{
  size_t memory;
  size_t input_size;
  size_t report_size;
  int cpu_count;
  int cpu_time;
  int real_time;
  int processes;
  int parallelism;
};

/* Returns 1 when disabled, 0 when configured, -1 on incomplete configuration. */
int jplag_get_limits(const struct ejudge_cfg *, struct jplag_limits *);

struct jplag_command_options
{
  const unsigned char *java_path;
  const unsigned char *jar_path;
  const unsigned char *input_dir;
  const unsigned char *result_path;
  const unsigned char *base_code_dir;
  const unsigned char *language;
  int heap_megabytes;
  int cpu_count;
  int similarity_threshold;
  int minimum_tokens;
};

/* Unmapped Ejudge compiler names return NULL, never a guessed language. */
const unsigned char *jplag_language_name(const unsigned char *short_name);
int jplag_module_count(void);
const unsigned char *jplag_module_name(int index);
const unsigned char *jplag_module_suffix(const unsigned char *name);
int jplag_submission_name(unsigned char *buf, size_t size, int run_id);
int jplag_parse_submission_name(const unsigned char *name, int *p_run_id);

/* Build an exec argv for JPlag 6.3.0, not a shell command. The caller must
 * separately enforce OS resource limits, isolation and a clean environment.
 * JVM flags below do not replace those mandatory limits. */
int jplag_build_command(const struct jplag_command_options *, char ***p_argv);
void jplag_free_command(char **argv);

/* Copy a plain or GZIP source into a private snapshot, without truncation.
 * dir_fd belongs to the caller; name must be one generated file component.
 * On error the partial destination is removed and *p_size is zero. */
int jplag_copy_source(const unsigned char *path, int flags, int dir_fd,
                     const unsigned char *name, size_t max_size, size_t *p_size);

/* Synchronous worker entry point: call only in a separate job child process.
 * work_dir is a private snapshot with input/ and optional base/ directories.
 * Uses the existing suid container; unsupported mandatory limits fail closed. */
int jplag_run_analysis(const struct ejudge_cfg *, const unsigned char *work_dir,
                       const unsigned char *language, int threshold, int has_base, FILE *log_f);
int jplag_run_analysis_2(const struct ejudge_cfg *, const unsigned char *work_dir,
                         const unsigned char *language, int threshold, int minimum_tokens, int has_base, FILE *log_f);
int jplag_read_log_tail(int job_fd, int group, int worker, unsigned char *buf, size_t size);

int ns_jplag_owner_alive(struct cJSON *state);
void ns_jplag_render(FILE *, struct http_request_info *, const struct contest_desc *, struct contest_extra *);
int ns_priv_jplag_operation(FILE *, FILE *, struct http_request_info *, const struct contest_desc *, struct contest_extra *);

/* Private contest-local history, outside htdocs. All returned descriptors are
 * owned by the caller. Hold the job lock across each read/modify/write cycle. */
int jplag_open_store(const unsigned char *var_dir);
int jplag_open_job(int store_fd, const unsigned char *job_id, int create_flag);
int jplag_lock_job(int job_fd);
struct cJSON *jplag_read_json(int job_fd, const unsigned char *name);
int jplag_write_json(int job_fd, const unsigned char *name, struct cJSON *value);

#endif /* __JPLAG_H__ */
