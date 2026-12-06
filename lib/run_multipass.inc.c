/* -*- c -*- */
/* Copyright (C) 2026 Ejudge fork contributors. */
/* Modified by Artem Mirijanyan. */
/* Distributed under the GNU GPL, version 2 or any later version. */

/* Included by run_common.c to reuse its single-execution and report machinery. */

static int
run_pass_copy(const unsigned char *source, const unsigned char *dest, long long limit)
{
  int in = open(source, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC);
  if (in < 0) return -1;
  struct stat st;
  int out = -1, result = -1;
  if (fstat(in, &st) < 0 || !S_ISREG(st.st_mode) || st.st_size < 0 || st.st_size > limit) goto done;
  out = open(dest, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
  if (out < 0) goto done;
  unsigned char buffer[16384];
  long long total = 0;
  while (1) {
    ssize_t size = read(in, buffer, sizeof(buffer));
    if (size < 0 && errno == EINTR) continue;
    if (size < 0) goto done;
    if (!size) break;
    if ((total += size) > limit) goto done;
    ssize_t offset = 0;
    while (offset < size) {
      ssize_t written = write(out, buffer + offset, size - offset);
      if (written < 0 && errno == EINTR) continue;
      if (written <= 0) goto done;
      offset += written;
    }
  }
  result = 0;
done:
  close(in);
  if (out >= 0) {
    if (close(out) < 0) result = -1;
    if (result < 0) unlink(dest);
  }
  return result;
}

static void
run_pass_feedback(struct run_pass_context *context, const unsigned char *log_path)
{
  const char *names[] = { "judgemessage.txt", "teammessage.txt", NULL };
  for (int i = 0; names[i]; ++i) {
    unsigned char path[PATH_MAX], data[16385];
    snprintf(path, sizeof(path), "%s/%s", context->feedback, names[i]);
    int fd = open(path, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC);
    if (fd < 0) continue;
    struct stat st;
    if (fstat(fd, &st) >= 0 && S_ISREG(st.st_mode)) {
      ssize_t size = read(fd, data, sizeof(data) - 1);
      if (size > 0) {
        data[size] = 0;
        append_msg_to_log(log_path, "%s: %s", names[i], data);
      }
    }
    close(fd);
    unlink(path);
  }
}

static int
run_pass_finish(struct run_pass_context *context, const unsigned char *log_path)
{
  unsigned char next[PATH_MAX];
  struct stat st;
  snprintf(next, sizeof(next), "%s/nextpass.in", context->feedback);
  if (lstat(next, &st) < 0) {
    if (errno == ENOENT) return RUN_OK;
    append_msg_to_log(log_path, "cannot inspect nextpass.in");
    return RUN_CHECK_FAILED;
  }
  if (context->index >= context->count) {
    append_msg_to_log(log_path, "validator requested a pass beyond run_count=%d", context->count);
    return RUN_CHECK_FAILED;
  }
  snprintf(context->input, sizeof(context->input), "%s/input-%d", context->dir, context->index + 1);
  if (run_pass_copy(next, context->input, context->file_limit) < 0) {
    append_msg_to_log(log_path, "invalid or oversized nextpass.in (limit %lld bytes)", context->file_limit);
    return RUN_CHECK_FAILED;
  }
  unlink(next);
  context->more = 1;
  return RUN_OK;
}

static void
run_pass_save(struct run_pass_context *context, const unsigned char *input,
              const unsigned char *output, const unsigned char *error, const unsigned char *checker)
{
  const unsigned char *sources[] = { input, output, error, checker };
  const char *suffixes[] = { "i", "o", "e", "c" };
  for (int i = 0; i < 4; ++i) {
    struct stat st;
    if (!sources[i] || !sources[i][0] || lstat(sources[i], &st) < 0 || !S_ISREG(st.st_mode)) continue;
    unsigned char path[PATH_MAX], entry[64];
    if (context->archive) {
      snprintf(entry, sizeof(entry), "%06d.p%02d.%s", context->test_num, context->index, suffixes[i]);
      full_archive_append_file(context->archive, entry, 0, sources[i]);
    }
    if (i == 0 && context->index != 1) continue;
    snprintf(path, sizeof(path), "%s/last.%s", context->dir, suffixes[i]);
    unlink(path);
    /* A link preserves complete files across the existing check-dir cleanup.
       Fall back to the existing copy helper if the two directories differ. */
    if (link(sources[i], path) < 0) {
      generic_copy_file(0, NULL, sources[i], NULL, 0, NULL, path, NULL);
    }
  }
}

static int
run_pass_mask(const struct super_run_in_problem_packet *problem, int count, unsigned long long *mask)
{
  const unsigned char *p = problem->interactor_runs;
  *mask = 0;
  if (!p || !*p) {
    *mask = problem->checker_protocol && !strcmp(problem->checker_protocol, "multipass")
      ? ~0ULL : 1;
    return 0;
  }
  while (*p) {
    while (isspace(*p) || *p == ',') ++p;
    if (!*p) break;
    if (!isdigit(*p)) return -1;
    char *end = NULL;
    errno = 0;
    long number = strtol(p, &end, 10);
    if (errno || number < 1 || number > count || (*end && !isspace((unsigned char) *end) && *end != ',')) return -1;
    *mask |= 1ULL << (number - 1);
    p = (unsigned char *) end;
  }
  return *mask ? 0 : -1;
}

static int
run_one_test(
        const struct ejudge_cfg *config,
        serve_state_t state,
        const struct super_run_in_packet *srp,
        const struct section_tester_data *tst,
        struct AgentClient *agent,
        int cur_test,
        struct run_test_info_vector *tests,
        full_archive_t far,
        const unsigned char *exe_name,
        const unsigned char *report_path,
        const unsigned char *check_cmd,
        const unsigned char *interactor_cmd,
        char **start_env,
        int open_tests_count,
        const int *open_tests_val,
        int test_score_count,
        const int *test_score_val,
        long long expected_free_space,
        int *p_has_real_time,
        int *p_has_max_memory_used,
        int *p_has_max_rss,
        long *p_report_time_limit_ms,
        long *p_report_real_time_limit_ms,
        int utf8_mode,
        const unsigned char *mirror_dir,
        const struct remap_spec *remaps,
        int user_input_mode,
        const unsigned char *inp_data,
        size_t inp_size,
        const unsigned char *src_path,
        const unsigned char *test_dir,
        const unsigned char *corr_dir,
        const unsigned char *info_dir,
        const unsigned char *tgz_dir,
        const struct run_properties *run_props)
{
  const struct super_run_in_problem_packet *problem = srp->problem;
  int count = problem->run_count > 0 ? problem->run_count : 1;
  int checker_controls_passes = problem->checker_protocol && !strcmp(problem->checker_protocol, "multipass");
  if (user_input_mode || (count == 1 && !checker_controls_passes)) {
    return run_one_test_pass(config, state, srp, tst, agent, cur_test, tests, far, exe_name, report_path,
                             check_cmd, interactor_cmd, start_env, open_tests_count, open_tests_val,
                             test_score_count, test_score_val, expected_free_space,
                             p_has_real_time, p_has_max_memory_used, p_has_max_rss,
                             p_report_time_limit_ms, p_report_real_time_limit_ms, utf8_mode,
                             mirror_dir, remaps, user_input_mode, inp_data, inp_size, src_path,
                             test_dir, corr_dir, info_dir, tgz_dir, run_props, NULL);
  }

  struct run_pass_context context = {};
  context.count = count;
  context.checker_controls_passes = checker_controls_passes;
  context.test_num = cur_test;
  context.archive = far;
  context.file_limit = problem->max_file_size > 0 ? problem->max_file_size : 16LL * 1024 * 1024;
  snprintf(context.dir, sizeof(context.dir), "%s/multipass-XXXXXX", state->global->run_work_dir);
  if (!mkdtemp(context.dir)) return RUN_CHECK_FAILED;
  snprintf(context.feedback, sizeof(context.feedback), "%s/feedback", context.dir);
  unsigned char trace_path[PATH_MAX];
  snprintf(trace_path, sizeof(trace_path), "%s/trace", context.dir);
  FILE *trace = fopen(trace_path, "w");
  int status = RUN_CHECK_FAILED;
  unsigned long long interactor_mask = 0;
  long max_time = 0, max_real_time = 0;
  unsigned long max_memory = 0;
  long long max_rss = 0;
  if (!trace || mkdir(context.feedback, 0700) < 0 || count > 64
      || run_pass_mask(problem, count, &interactor_mask) < 0) goto done;

  struct super_run_in_packet phase_packet = *srp;
  struct super_run_in_global_packet phase_global = *srp->global;
  struct super_run_in_problem_packet phase_problem = *problem;
  phase_packet.global = &phase_global;
  phase_packet.problem = &phase_problem;
  /* Capture normal report data for each pass; preserve full files separately. */
  phase_global.enable_full_archive = 0;
  for (context.index = 1; context.index <= count; ++context.index) {
    context.more = 0;
    unsigned char previous_input[PATH_MAX];
    snprintf(previous_input, sizeof(previous_input), "%s", context.input);
    const unsigned char *phase_interactor = interactor_cmd;
    if (!(interactor_mask & (1ULL << (context.index - 1)))) phase_interactor = NULL;
    if (context.index > 1) phase_problem.test_checker_cmd = NULL;
    status = run_one_test_pass(config, state, &phase_packet, tst, agent, cur_test, tests, NULL, exe_name, report_path,
                             check_cmd, phase_interactor, start_env, open_tests_count, open_tests_val,
                             test_score_count, test_score_val, expected_free_space,
                             p_has_real_time, p_has_max_memory_used, p_has_max_rss,
                             p_report_time_limit_ms, p_report_real_time_limit_ms, utf8_mode,
                             mirror_dir, remaps, user_input_mode, inp_data, inp_size, src_path,
                             test_dir, corr_dir, info_dir, tgz_dir, run_props, &context);
    if (previous_input[0]) unlink(previous_input);
    if (status < 0 || tests->size != cur_test + 1) break;
    struct run_test_info *info = &tests->data[cur_test];
    if (info->times > max_time) max_time = info->times;
    if (info->real_time > max_real_time) max_real_time = info->real_time;
    if (info->max_memory_used > max_memory) max_memory = info->max_memory_used;
    if (info->max_rss > max_rss) max_rss = info->max_rss;
    fprintf(trace, "Pass %d: %s, CPU %ld ms, real %ld ms\n", context.index,
            run_status_short_str(status), info->times, info->real_time);
    if (info->chk_out.data && info->chk_out.stored_size > 0) {
      fwrite(info->chk_out.data, 1, info->chk_out.stored_size, trace);
      fputc('\n', trace);
    }
    if (status != RUN_OK || !context.more) break;
    free_run_test_info(info);
    --tests->size;
  }
  if (tests->size == cur_test + 1) {
    struct run_test_info *info = &tests->data[cur_test];
    info->times = max_time;
    info->real_time = max_real_time;
    info->max_memory_used = max_memory;
    info->max_rss = max_rss;
    fclose(trace); trace = NULL;
    xfree(info->chk_out.data);
    memset(&info->chk_out, 0, sizeof(info->chk_out));
    read_run_test_file(srp->global, &info->chk_out, trace_path, utf8_mode);
    unsigned char original_input[PATH_MAX];
    snprintf(original_input, sizeof(original_input), "%s/last.i", context.dir);
    xfree(info->input.data);
    memset(&info->input, 0, sizeof(info->input));
    read_run_test_file(srp->global, &info->input, original_input, utf8_mode);
    if (far) {
      const char *suffixes[] = { "i", "o", "e", "c" };
      struct run_test_file *files[] = { &info->input, &info->output, &info->error, &info->chk_out };
      for (int i = 0; i < 4; ++i) {
        unsigned char path[PATH_MAX], entry[64];
        snprintf(path, sizeof(path), "%s/last.%s", context.dir, suffixes[i]);
        if (i == 3) snprintf(path, sizeof(path), "%s", trace_path);
        if (access(path, R_OK) == 0) {
          snprintf(entry, sizeof(entry), "%06d.%s", cur_test, suffixes[i]);
          full_archive_append_file(far, entry, 0, path);
          xfree(files[i]->data);
          memset(files[i], 0, sizeof(*files[i]));
          files[i]->is_archived = 1;
        }
      }
      filehash_get(original_input, info->input_digest);
      info->has_input_digest = 1;
    }
  }
 done:
  if (trace) fclose(trace);
  remove_directory_recursively(context.dir, 0);
  return status;
}
