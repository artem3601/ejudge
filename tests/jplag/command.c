/* Copyright (C) 2026 Ejudge fork contributors. */
/* Modified by Artem Mirijanyan. */
/* Distributed under the GNU GPL, version 2 or any later version. */

#include "ejudge/jplag.h"

#include <stdio.h>
#include <string.h>

int
main(int argc, char **argv)
{
  if (argc != 5 && argc != 6) return 2;
  struct jplag_command_options options = {
    .java_path = (const unsigned char *) argv[1],
    .jar_path = (const unsigned char *) argv[2],
    .input_dir = (const unsigned char *) argv[3],
    .result_path = (const unsigned char *) argv[4],
    .base_code_dir = argc == 6 ? (const unsigned char *) argv[5] : NULL,
    .language = (const unsigned char *) "cpp",
    .heap_megabytes = 384, .cpu_count = 1, .similarity_threshold = 70,
  };
  char **command = NULL;
  if (jplag_build_command(&options, &command) < 0) return 2;
  for (int i = 0; command[i]; ++i) {
    if (fwrite(command[i], 1, strlen(command[i]) + 1, stdout) != strlen(command[i]) + 1) return 1;
  }
  jplag_free_command(command);
  return ferror(stdout) ? 1 : 0;
}
