/* -*- mode: c -*- */
/* Copyright (C) 2026 Ejudge fork contributors. */
/* Modified by Artem Mirijanyan. */
/* Distributed under the GNU GPL, version 2 or any later version. */

#include "ejudge/jplag.h"
#include "ejudge/cJSON.h"
#include "ejudge/xalloc.h"

#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>

enum { JPLAG_MAX_JSON_SIZE = 4 * 1024 * 1024 };

int
jplag_read_log_tail(int job_fd, int group, int worker, unsigned char *buf, size_t size)
{
  if (!buf || size < 2 || group < 0) return -1;
  buf[0] = 0;
  char name[64];
  snprintf(name, sizeof(name), "work_%d", group);
  int directory = openat(job_fd, name, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
  if (directory < 0) return -1;
  int fd = openat(directory, worker ? "worker.log" : "analysis.log", O_RDONLY | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK);
  close(directory);
  if (fd < 0) return -1;
  struct stat stb;
  int result = -1;
  if (fstat(fd, &stb) < 0 || !S_ISREG(stb.st_mode)) goto cleanup;
  if (stb.st_size >= size && lseek(fd, stb.st_size - size + 1, SEEK_SET) < 0) goto cleanup;
  size_t used = 0;
  while (used < size - 1) {
    ssize_t count = read(fd, buf + used, size - used - 1);
    if (count < 0 && errno == EINTR) continue;
    if (count < 0) goto cleanup;
    if (!count) break;
    used += count;
  }
  for (size_t i = 0; i < used; ++i) if (!buf[i]) buf[i] = '?';
  buf[used] = 0;
  result = used;
cleanup:
  close(fd);
  return result;
}

static int
private_directory(int fd)
{
  struct stat stb;
  if (fstat(fd, &stb) < 0) return -1;
  if (!S_ISDIR(stb.st_mode) || stb.st_uid != getuid() || (stb.st_mode & 077)) {
    errno = EACCES;
    return -1;
  }
  return 0;
}

static int
valid_json_name(const unsigned char *name)
{
  return name && (!strcmp((const char *) name, "state.json")
                 || !strcmp((const char *) name, "plan.json")
                 || !strcmp((const char *) name, "reviews.json"));
}

int
jplag_open_store(const unsigned char *var_dir)
{
  if (!var_dir || var_dir[0] != '/') { errno = EINVAL; return -1; }
  int parent = open((const char *) var_dir, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
  if (parent < 0) return -1;
  int result = -1, saved_errno;
  if (mkdirat(parent, "jplag", 0700) < 0 && errno != EEXIST) goto cleanup;
  result = openat(parent, "jplag", O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
  if (result >= 0 && private_directory(result) < 0) {
    close(result);
    result = -1;
  }
cleanup:
  saved_errno = errno;
  close(parent);
  errno = saved_errno;
  return result;
}

int
jplag_open_job(int store_fd, const unsigned char *job_id, int create_flag)
{
  static const unsigned char alphabet[] = "0123456789ABCDEFGHJKMNPQRSTVWXYZ";
  if (!job_id || strnlen((const char *) job_id, 27) != 26 || job_id[0] > '7') {
    errno = EINVAL;
    return -1;
  }
  for (int i = 0; i < 26; ++i) {
    if (!strchr((const char *) alphabet, job_id[i])) { errno = EINVAL; return -1; }
  }
  if (private_directory(store_fd) < 0) return -1;
  if (create_flag && mkdirat(store_fd, (const char *) job_id, 0700) < 0) return -1;
  int fd = openat(store_fd, (const char *) job_id, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
  if (fd >= 0 && private_directory(fd) < 0) {
    int saved_errno = errno;
    close(fd);
    errno = saved_errno;
    return -1;
  }
  return fd;
}

int
jplag_lock_job(int job_fd)
{
  struct stat stb;
  if (private_directory(job_fd) < 0) return -1;
  int fd = openat(job_fd, "lock", O_RDWR | O_CREAT | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK, 0600);
  if (fd < 0) return -1;
  if (fstat(fd, &stb) < 0) goto fail;
  if (!S_ISREG(stb.st_mode) || stb.st_nlink != 1 || stb.st_uid != getuid() || (stb.st_mode & 077)) {
    errno = EACCES;
    goto fail;
  }
  if (flock(fd, LOCK_EX | LOCK_NB) < 0) goto fail;
  return fd;
fail:;
  int saved_errno = errno;
  close(fd);
  errno = saved_errno;
  return -1;
}

struct cJSON *
jplag_read_json(int job_fd, const unsigned char *name)
{
  struct stat stb;
  char *text = NULL;
  cJSON *result = NULL;
  if (!valid_json_name(name)) { errno = EINVAL; return NULL; }
  if (private_directory(job_fd) < 0) return NULL;
  int fd = openat(job_fd, (const char *) name, O_RDONLY | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK);
  if (fd < 0) return NULL;
  if (fstat(fd, &stb) < 0) goto cleanup;
  if (!S_ISREG(stb.st_mode) || stb.st_nlink != 1 || stb.st_uid != getuid()
      || (stb.st_mode & 077) || stb.st_size <= 0 || stb.st_size > JPLAG_MAX_JSON_SIZE) {
    errno = EINVAL;
    goto cleanup;
  }
  size_t size = stb.st_size, count = 0;
  text = xmalloc(size + 1);
  while (count < size) {
    ssize_t value = read(fd, text + count, size - count);
    if (value < 0 && errno == EINTR) continue;
    if (value <= 0) { if (!value) errno = EIO; goto cleanup; }
    count += value;
  }
  text[size] = 0;
  if (memchr(text, 0, size)) { errno = EINVAL; goto cleanup; }
  result = cJSON_ParseWithOpts(text, NULL, 1);
  if (!result || (result->type & 255) != cJSON_Object) {
    cJSON_Delete(result);
    result = NULL;
    errno = EINVAL;
  }
cleanup:;
  int saved_errno = errno;
  xfree(text);
  close(fd);
  errno = saved_errno;
  return result;
}

int
jplag_write_json(int job_fd, const unsigned char *name, struct cJSON *value)
{
  if (!valid_json_name(name) || !value || (value->type & 255) != cJSON_Object) { errno = EINVAL; return -1; }
  if (private_directory(job_fd) < 0) return -1;
  char *text = cJSON_PrintUnformatted(value);
  if (!text) { errno = ENOMEM; return -1; }
  size_t size = strlen(text);
  if (size > JPLAG_MAX_JSON_SIZE) { xfree(text); errno = EFBIG; return -1; }
  /* One writer holds the job lock. O_EXCL also prevents symlink replacement.
   * An interrupted writer can leave only this private temporary file. */
  unsigned char temporary[64];
  snprintf((char *) temporary, sizeof(temporary), ".%s.tmp", name);
  if (unlinkat(job_fd, (const char *) temporary, 0) < 0 && errno != ENOENT) {
    int saved_errno = errno;
    xfree(text);
    errno = saved_errno;
    return -1;
  }
  int fd = openat(job_fd, (const char *) temporary, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600);
  if (fd < 0) { int saved_errno = errno; xfree(text); errno = saved_errno; return -1; }
  int result = -1;
  size_t written = 0;
  while (written < size) {
    ssize_t count = write(fd, text + written, size - written);
    if (count < 0 && errno == EINTR) continue;
    if (count <= 0) { if (!count) errno = EIO; goto cleanup; }
    written += count;
  }
  if (fsync(fd) < 0) goto cleanup;
  if (close(fd) < 0) { fd = -1; goto cleanup; }
  fd = -1;
  if (renameat(job_fd, (const char *) temporary, job_fd, (const char *) name) < 0) goto cleanup;
  if (fsync(job_fd) < 0) goto cleanup;
  result = 0;
cleanup:;
  int saved_errno = errno;
  if (fd >= 0) close(fd);
  if (result < 0) unlinkat(job_fd, (const char *) temporary, 0);
  xfree(text);
  errno = saved_errno;
  return result;
}
