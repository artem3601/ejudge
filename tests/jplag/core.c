/* Copyright (C) 2026 Ejudge fork contributors. */
/* Modified by Artem Mirijanyan. */
/* Distributed under the GNU GPL, version 2 or any later version. */

#include "ejudge/jplag.h"
#include "ejudge/ejudge_cfg.h"

#include <assert.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define U(s) ((const unsigned char *) (s))

static const char *
option_value(char **argv, const char *name)
{
  for (int i = 0; argv[i]; ++i) {
    if (!strcmp(argv[i], name)) return argv[i + 1];
  }
  return NULL;
}

static struct ejudge_cfg *
parse_config(const char *text)
{
  FILE *f = tmpfile();
  assert(f);
  assert(fputs("<config><userdb_file>/tmp/users.xml</userdb_file>"
               "<email_program>/bin/false</email_program>"
               "<register_url>http://localhost/register</register_url>"
               "<register_email>test@localhost</register_email>", f) >= 0);
  if (strcmp(text, "<config/>")) {
    assert(!strncmp(text, "<config>", 8) && fputs(text + 8, f) >= 0);
  } else {
    assert(fputs("</config>", f) >= 0);
  }
  assert(!fseek(f, 0, SEEK_SET));
  /* The parser takes ownership of f. */
  return ejudge_cfg_parse_file("jplag-test.xml", f, 1);
}

int
main(void)
{
  assert(!strcmp((const char *) jplag_language_name(U("g++")), "cpp"));
  assert(!strcmp((const char *) jplag_language_name(U("python3")), "python3"));
  assert(!jplag_language_name(NULL) && !jplag_language_name(U("nonexistent-compiler")));
  assert(!strcmp((const char *) jplag_language_name(U("gccgo")), "go"));
  assert(!strcmp((const char *) jplag_language_name(U("rust")), "rust"));
  assert(!strcmp((const char *) jplag_language_name(U("perl")), "text"));
  assert(jplag_module_count() >= 17 && !jplag_module_suffix(U("nonexistent-parser")));
  int ids[] = { 0, 1, 999999, 1000000, INT_MAX };
  for (size_t i = 0; i < sizeof(ids) / sizeof(ids[0]); ++i) {
    unsigned char name[32];
    int result = -1;
    assert(!jplag_submission_name(name, sizeof(name), ids[i]));
    assert(!jplag_parse_submission_name(name, &result) && result == ids[i]);
  }
  const char *invalid[] = { "run_1", "run_0000000", "run_2147483648", "run_000001/..", "../run_000001", "run_-00001", "run_000001x" };
  for (size_t i = 0; i < sizeof(invalid) / sizeof(invalid[0]); ++i) {
    int result = 17;
    assert(jplag_parse_submission_name(U(invalid[i]), &result) < 0 && result == 17);
  }
  unsigned char small[4] = "abc";
  assert(jplag_submission_name(small, sizeof(small), 1) < 0 && !small[0]);

  struct jplag_command_options options = {
    .java_path = U("/opt/java/bin/java"), .jar_path = U("/opt/jplag.jar"),
    .input_dir = U("/private/input space;$(false)"), .result_path = U("/private/result.jplag"),
    .language = U("cpp"), .heap_megabytes = 512, .cpu_count = 1, .similarity_threshold = 73,
  };
  char **argv = NULL;
  assert(!jplag_build_command(&options, &argv));
  assert(!strcmp(argv[0], (const char *) options.java_path));
  assert(option_value(argv, "--skip-version-check"));
  assert(!strcmp(option_value(argv, "--mode"), "RUN"));
  assert(!strcmp(option_value(argv, "--similarity-threshold"), "0.73"));
  assert(!strcmp(option_value(argv, "--shown-comparisons"), "-1"));
  assert(!strcmp(option_value(argv, "--"), (const char *) options.input_dir));
  assert(!option_value(argv, "--base-code"));
  assert(!option_value(argv, "--min-tokens"));
  assert(!strcmp(option_value(argv, "--suffixes"), ".cpp"));
  jplag_free_command(argv);
  options.base_code_dir = U("/private/base");
  options.minimum_tokens = 5;
  options.similarity_threshold = 100;
  assert(!jplag_build_command(&options, &argv));
  assert(!strcmp(option_value(argv, "--similarity-threshold"), "1.00"));
  assert(!strcmp(option_value(argv, "--base-code"), "/private/base"));
  assert(!strcmp(option_value(argv, "--min-tokens"), "5"));
  jplag_free_command(argv);
  options.input_dir = U("/private/input,other");
  assert(jplag_build_command(&options, &argv) < 0 && !argv);
  options.input_dir = U("relative");
  assert(jplag_build_command(&options, &argv) < 0 && !argv);
  options.input_dir = U("/private/input");
  options.similarity_threshold = 101;
  assert(jplag_build_command(&options, &argv) < 0 && !argv);
  options.similarity_threshold = 0;
  options.language = U("--mode=VIEW");
  assert(jplag_build_command(&options, &argv) < 0 && !argv);

  struct ejudge_cfg *cfg = parse_config("<config/>");
  assert(cfg && !cfg->jplag_jar_path && !cfg->jplag_max_memory);
  struct jplag_limits limits;
  assert(jplag_get_limits(cfg, &limits) == 1);
  cfg->jplag_jar_path = (unsigned char *) strdup("/opt/jplag.jar");
  assert(jplag_get_limits(cfg, &limits) < 0);
  cfg->jplag_java_path = (unsigned char *) strdup("/opt/java/bin/java");
  assert(!jplag_get_limits(cfg, &limits) && limits.memory == 1073741824
         && limits.processes == 128 && limits.cpu_count == 1 && limits.parallelism == 1);
  cfg->jplag_max_memory = -1;
  assert(jplag_get_limits(cfg, &limits) < 0);
  ejudge_cfg_free(cfg);
  cfg = parse_config("<config><jplag_jar_path>/opt/jplag.jar</jplag_jar_path>"
                     "<jplag_java_path>/opt/java/bin/java</jplag_java_path>"
                     "<jplag_viewer_dir>/opt/jplag/viewer</jplag_viewer_dir>"
                     "<jplag_max_memory>1073741824</jplag_max_memory>"
                     "<jplag_cpu_count>1</jplag_cpu_count><jplag_cpu_limit>300</jplag_cpu_limit>"
                     "<jplag_real_time_limit>600</jplag_real_time_limit>"
                     "<jplag_max_processes>128</jplag_max_processes><jplag_parallelism>1</jplag_parallelism>"
                     "<jplag_max_input_size>67108864</jplag_max_input_size>"
                     "<jplag_max_report_size>268435456</jplag_max_report_size></config>");
  assert(cfg && cfg->jplag_max_memory == 1073741824 && cfg->jplag_max_processes == 128);
  assert(cfg->jplag_max_report_size == 268435456 && cfg->jplag_cpu_limit == 300);
  ejudge_cfg_free(cfg);
  const char *bad_config[] = {
    "<config><jplag_jar_path>relative.jar</jplag_jar_path></config>",
    "<config><jplag_max_memory>128</jplag_max_memory></config>",
    "<config><jplag_cpu_count>0</jplag_cpu_count></config>",
    "<config><jplag_parallelism>1</jplag_parallelism><jplag_parallelism>2</jplag_parallelism></config>",
    "<config><jplag_real_time_limit>999999999999999999999</jplag_real_time_limit></config>",
    "<config><jplag_max_processes>128x</jplag_max_processes></config>",
    "<config><jplag_cpu_limit/></config>",
  };
  for (size_t i = 0; i < sizeof(bad_config) / sizeof(bad_config[0]); ++i) assert(!parse_config(bad_config[i]));
  puts("PASS: JPlag argv, canonical run IDs, optional configuration and invalid limits");
  return 0;
}
