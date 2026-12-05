/* Copyright (C) 2026 Ejudge fork contributors. */
/* Modified by Artem Mirijanyan. */
/* Distributed under the GNU GPL, version 2 or any later version. */

#include "ejudge/jplag.h"
#include "ejudge/fileutl.h"

#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#include <zlib.h>

#define U(s) ((const unsigned char *) (s))

int
main(void)
{
  char directory[] = "/tmp/ejudge-jplag-snapshot-XXXXXX";
  assert(mkdtemp(directory));
  int dir_fd = open(directory, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
  assert(dir_fd >= 0);
  unsigned char input[4096], gzip_path[4096], symlink_path[4096], fifo_path[4096];
  snprintf((char *) input, sizeof(input), "%s/input.cpp", directory);
  snprintf((char *) gzip_path, sizeof(gzip_path), "%s/input.gz", directory);
  snprintf((char *) symlink_path, sizeof(symlink_path), "%s/link", directory);
  snprintf((char *) fifo_path, sizeof(fifo_path), "%s/fifo", directory);
  int fd = open((const char *) input, O_WRONLY | O_CREAT | O_EXCL, 0600);
  assert(fd >= 0 && write(fd, "abcdef", 6) == 6 && !close(fd));
  gzFile compressed = gzopen((const char *) gzip_path, "wb");
  assert(compressed && gzwrite(compressed, "abcdef", 6) == 6 && gzclose(compressed) == Z_OK);
  size_t size = 99;
  assert(!jplag_copy_source(input, 0, dir_fd, U("plain.cpp"), 6, &size) && size == 6);
  assert(!jplag_copy_source(gzip_path, GZIP, dir_fd, U("compressed.cpp"), 6, &size) && size == 6);
  struct stat stb;
  assert(!fstatat(dir_fd, "plain.cpp", &stb, 0) && (stb.st_mode & 0777) == 0600);
  fd = openat(dir_fd, "compressed.cpp", O_RDONLY);
  char buf[16] = {};
  assert(fd >= 0 && read(fd, buf, sizeof(buf)) == 6 && !strcmp(buf, "abcdef") && !close(fd));
  assert(jplag_copy_source(input, 0, dir_fd, U("large.cpp"), 5, &size) < 0 && errno == EFBIG && !size);
  assert(jplag_copy_source(gzip_path, GZIP, dir_fd, U("large.cpp"), 5, &size) < 0 && errno == EFBIG && !size);
  assert(fstatat(dir_fd, "large.cpp", &stb, 0) < 0 && errno == ENOENT);
  /* Failed O_EXCL must never remove or overwrite an existing snapshot. */
  assert(jplag_copy_source(input, 0, dir_fd, U("plain.cpp"), 6, &size) < 0 && errno == EEXIST);
  assert(!fstatat(dir_fd, "plain.cpp", &stb, 0) && stb.st_size == 6);
  assert(jplag_copy_source(input, 0, dir_fd, U("../escaped.cpp"), 6, &size) < 0 && errno == EINVAL);
  assert(!symlink((const char *) input, (const char *) symlink_path));
  assert(jplag_copy_source(symlink_path, 0, dir_fd, U("link.cpp"), 6, &size) < 0);
  assert(!mkfifo((const char *) fifo_path, 0600));
  assert(jplag_copy_source(fifo_path, 0, dir_fd, U("fifo.cpp"), 6, &size) < 0 && errno == EINVAL);
  /* A corrupt gzip footer must fail instead of silently accepting partial text. */
  assert(!stat((const char *) gzip_path, &stb) && stb.st_size > 8);
  assert(!truncate((const char *) gzip_path, stb.st_size - 8));
  assert(jplag_copy_source(gzip_path, GZIP, dir_fd, U("bad.cpp"), 64, &size) < 0);
  assert(fstatat(dir_fd, "bad.cpp", &stb, 0) < 0 && errno == ENOENT);
  const char *names[] = { "input.cpp", "input.gz", "link", "fifo", "plain.cpp", "compressed.cpp" };
  for (size_t i = 0; i < sizeof(names) / sizeof(names[0]); ++i) assert(!unlinkat(dir_fd, names[i], 0));
  assert(!close(dir_fd) && !rmdir(directory));
  puts("PASS: bounded plain/gzip snapshots, no truncation, symlink/FIFO rejection and partial cleanup");
  return 0;
}
