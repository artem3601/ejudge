/* -*- mode: c -*- */
/* Copyright (C) 2026 Ejudge fork contributors. */
/* Modified by Artem Mirijanyan. */
/* Distributed under the GNU GPL, version 2 or any later version. */

#include "ejudge/config.h"
#include "ejudge/jplag.h"
#include "ejudge/ejudge_cfg.h"
#include "ejudge/exec.h"

#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

int
jplag_get_limits(const struct ejudge_cfg *config, struct jplag_limits *limits)
{
  if (!config || !limits) return -1;
  memset(limits, 0, sizeof(*limits));
  if (!config->jplag_jar_path || !config->jplag_jar_path[0]) return 1;
  if (config->jplag_jar_path[0] != '/' || !config->jplag_java_path
      || config->jplag_java_path[0] != '/') return -1;
  long long memory = config->jplag_max_memory ? config->jplag_max_memory : 1073741824;
  long long input = config->jplag_max_input_size ? config->jplag_max_input_size : 67108864;
  long long report = config->jplag_max_report_size ? config->jplag_max_report_size : 268435456;
  long long cpus = config->jplag_cpu_count ? config->jplag_cpu_count : 1;
  long long cpu_time = config->jplag_cpu_limit ? config->jplag_cpu_limit : 300;
  long long real_time = config->jplag_real_time_limit ? config->jplag_real_time_limit : 600;
  long long processes = config->jplag_max_processes ? config->jplag_max_processes : 128;
  long long parallelism = config->jplag_parallelism ? config->jplag_parallelism : 1;
  if (memory < 134217728 || memory > 17179869184LL || (size_t) memory != memory
      || input < 1024 || input > 1073741824 || report < 1024 || report > 2147483648LL
      || cpus < 1 || cpus > 64 || cpu_time < 1 || cpu_time > 86400
      || real_time < 1 || real_time > 86400 || processes < 16 || processes > 4096
      || parallelism < 1 || parallelism > 16) return -1;
  limits->memory = memory;
  limits->input_size = input;
  limits->report_size = report;
  limits->cpu_count = cpus;
  limits->cpu_time = cpu_time;
  limits->real_time = real_time;
  limits->processes = processes;
  limits->parallelism = parallelism;
  return 0;
}

int
jplag_run_analysis_2(
        const struct ejudge_cfg *config,
        const unsigned char *work_dir,
        const unsigned char *language,
        int threshold,
        int minimum_tokens,
        int has_base,
        FILE *log_f)
{
  struct jplag_limits limits;
  struct stat stb;
  char **argv = NULL;
  tTask *task = NULL;
  int retval = -1;
  unsigned char options[128], report_path[PATH_MAX];

  if (jplag_get_limits(config, &limits) != 0 || !work_dir || work_dir[0] != '/'
      || lstat((const char *) work_dir, &stb) < 0 || !S_ISDIR(stb.st_mode)
      || stb.st_uid != getuid() || (stb.st_mode & 077) != 0) {
    if (log_f) fprintf(log_f, "JPlag: invalid configuration or private snapshot directory\n");
    return -1;
  }
  struct jplag_command_options command = {
    .java_path = config->jplag_java_path,
    .jar_path = config->jplag_jar_path,
    .input_dir = (const unsigned char *) "/sandbox/input",
    .result_path = (const unsigned char *) "/sandbox/report.jplag",
    .base_code_dir = has_base ? (const unsigned char *) "/sandbox/base" : NULL,
    .language = language,
    .heap_megabytes = (limits.memory / 1048576) * 3 / 4,
    .cpu_count = limits.cpu_count,
    .similarity_threshold = threshold,
    .minimum_tokens = minimum_tokens,
  };
  if (jplag_build_command(&command, &argv) < 0) goto cleanup;
  if (snprintf((char *) report_path, sizeof(report_path), "%s/report.jplag", work_dir) >= sizeof(report_path)) goto cleanup;
  if (lstat((const char *) report_path, &stb) == 0 || errno != ENOENT) goto cleanup;
  /* The helper opens redirections after changing the snapshot owner. Using
   * the inherited directory avoids traversing the private history parent. */
  if (chdir((const char *) work_dir) < 0) goto cleanup;

  task = task_New();
  task_pzAddArgs(task, argv);
  task_SetPathAsArg0(task);
  task_SetWorkingDir(task, (const char *) work_dir);
  task_SetSuidHelperDir(task, EJUDGE_SERVER_BIN_PATH);
  task_EnableContainer(task);
  task_SetLanguageName(task, "javac");
  task_DisableVMSizeLimit(task);
  task_SetRSSSize(task, limits.memory);
  task_SetMaxTime(task, limits.cpu_time);
  task_SetMaxRealTime(task, limits.real_time);
  task_SetMaxFileSize(task, limits.report_size);
  task_SetMaxOpenFileCount(task, 256);
  /* NPROC is per UID and would count concurrent solutions. The explicit
   * cgroup pids limit below accounts only for this analysis and its threads. */
  task_SetMaxProcessCount(task, 0);
  snprintf((char *) options, sizeof(options), "rmlP%dlq%d", limits.processes, limits.cpu_count);
  task_SetContainerOptions(task, (const char *) options);
  task_SetUmask(task, 077);
  task_ClearEnv(task);
  task_PutEnv(task, "PATH=/usr/bin:/bin");
  task_PutEnv(task, "LANG=C.UTF-8");
  task_PutEnv(task, "HOME=/tmp");
  task_PutEnv(task, "TMPDIR=/tmp");
  task_SetRedir(task, 0, TSR_FILE, "/dev/null", TSK_READ, 0);
  task_SetRedir(task, 1, TSR_FILE, "analysis.log", TSK_REWRITE, 0600);
  if (task_Start(task) < 0) {
    if (log_f) fprintf(log_f, "JPlag container startup failed: %s\n", task_GetErrorMessage(task));
    goto cleanup;
  }
  task_Wait(task);
  if (task_Status(task) != TSK_EXITED || task_ExitCode(task) != 0
      || task_WasCheckFailed(task) || task_IsTimeout(task) || task_IsRealTimeout(task)
      || task_IsMemoryLimit(task) || task_IsSecurityViolation(task)) {
    if (log_f) fprintf(log_f, "JPlag analysis failed (status %d)\n", task_Status(task));
    goto cleanup;
  }
  if (lstat((const char *) report_path, &stb) < 0 || !S_ISREG(stb.st_mode)
      || stb.st_nlink != 1 || stb.st_size <= 0 || (unsigned long long) stb.st_size > limits.report_size) {
    if (log_f) fprintf(log_f, "JPlag did not produce a valid report file\n");
    goto cleanup;
  }
  retval = 0;

cleanup:
  if (task) task_Delete(task);
  jplag_free_command(argv);
  return retval;
}

int
jplag_run_analysis(const struct ejudge_cfg *config, const unsigned char *work_dir,
                    const unsigned char *language, int threshold, int has_base, FILE *log_f)
{
  return jplag_run_analysis_2(config, work_dir, language, threshold, 0, has_base, log_f);
}
