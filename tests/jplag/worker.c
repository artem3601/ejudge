/* Copyright (C) 2026 Ejudge fork contributors. */
/* Modified by Artem Mirijanyan. */
/* Distributed under the GNU GPL, version 2 or any later version. */

#include "ejudge/jplag.h"
#include "ejudge/ejudge_cfg.h"

#include <stdio.h>

int
main(int argc, char **argv)
{
  if (argc != 4) return 2;
  struct ejudge_cfg config = {
    .jplag_java_path = (unsigned char *) argv[1],
    .jplag_jar_path = (unsigned char *) argv[2],
    .jplag_max_memory = 805306368,
    .jplag_cpu_limit = 30,
    .jplag_real_time_limit = 60,
    .jplag_max_report_size = 67108864,
  };
  return jplag_run_analysis(&config, (const unsigned char *) argv[3],
                            (const unsigned char *) "cpp", 70, 0, stderr) < 0;
}
