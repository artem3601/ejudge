/* Copyright (C) 2026 Ejudge fork contributors. */
/* Modified by Artem Mirijanyan. */
/* Distributed under the GNU GPL, version 2 or any later version. */

#include "ejudge/jplag.h"
#include "ejudge/cJSON.h"

#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

#define U(s) ((const unsigned char *) (s))

static void
write_text(int dir_fd, const char *name, const char *text)
{
  int fd = openat(dir_fd, name, O_WRONLY | O_CREAT | O_TRUNC, 0600);
  assert(fd >= 0);
  size_t size = strlen(text);
  assert(write(fd, text, size) == (ssize_t) size && !close(fd));
}

int
main(void)
{
  char path[] = "/tmp/ejudge-jplag-store-XXXXXX";
  assert(mkdtemp(path));
  int store = jplag_open_store(U(path));
  assert(store >= 0);
  const unsigned char *id = U("01KBDXZH000000000000000001");
  int job = jplag_open_job(store, id, 1);
  assert(job >= 0);
  assert(jplag_open_job(store, id, 1) < 0 && errno == EEXIST);
  assert(jplag_open_job(store, U("../../escape"), 1) < 0 && errno == EINVAL);
  assert(jplag_open_job(store, U("Z1KBDXZH000000000000000001"), 1) < 0 && errno == EINVAL);
  int lock = jplag_lock_job(job);
  assert(lock >= 0);
  pid_t pid = fork();
  assert(pid >= 0);
  if (!pid) {
    close(lock);
    int other = jplag_lock_job(job);
    _exit(other < 0 && (errno == EWOULDBLOCK || errno == EAGAIN) ? 0 : 1);
  }
  int status;
  assert(waitpid(pid, &status, 0) == pid && WIFEXITED(status) && !WEXITSTATUS(status));
  cJSON *value = cJSON_CreateObject();
  cJSON_AddStringToObject(value, "state", "queued");
  cJSON_AddNumberToObject(value, "contest_id", 1);
  assert(!jplag_write_json(job, U("state.json"), value));
  cJSON *read_value = jplag_read_json(job, U("state.json"));
  assert(read_value && !strcmp(cJSON_GetObjectItem(read_value, "state")->valuestring, "queued"));
  cJSON_Delete(read_value);
  assert(!jplag_write_json(job, U("reviews.json"), value));
  assert(jplag_write_json(job, U("../../state.json"), value) < 0 && errno == EINVAL);
  /* A crashed writer must not permanently prevent later atomic updates. */
  write_text(job, ".state.json.tmp", "incomplete");
  cJSON_ReplaceItemInObject(value, "state", cJSON_CreateString("running"));
  assert(!jplag_write_json(job, U("state.json"), value));
  struct stat stb;
  assert(fstatat(job, ".state.json.tmp", &stb, 0) < 0 && errno == ENOENT);
  assert(!unlinkat(job, "state.json", 0));
  assert(!symlinkat("reviews.json", job, "state.json"));
  assert(!jplag_read_json(job, U("state.json")));
  assert(!jplag_write_json(job, U("state.json"), value));
  read_value = jplag_read_json(job, U("reviews.json"));
  assert(read_value && !strcmp(cJSON_GetObjectItem(read_value, "state")->valuestring, "queued"));
  cJSON_Delete(read_value);
  const char *invalid[] = { "[]", "{\"state\":1} trailing", "{" };
  for (size_t i = 0; i < sizeof(invalid) / sizeof(invalid[0]); ++i) {
    write_text(job, "state.json", invalid[i]);
    assert(!jplag_read_json(job, U("state.json")) && errno == EINVAL);
  }
  assert(!fchmod(job, 0755));
  assert(!jplag_read_json(job, U("state.json")) && errno == EACCES);
  assert(!fchmod(job, 0700));
  cJSON_Delete(value);
  assert(!close(lock));
  lock = jplag_lock_job(job);
  assert(lock >= 0 && !close(lock));
  assert(!unlinkat(job, "state.json", 0));
  assert(!unlinkat(job, "reviews.json", 0));
  assert(!unlinkat(job, "lock", 0));
  assert(!close(job));
  assert(!unlinkat(store, (const char *) id, AT_REMOVEDIR));
  assert(!close(store));
  unsigned char store_path[4096];
  snprintf((char *) store_path, sizeof(store_path), "%s/jplag", path);
  assert(!rmdir((const char *) store_path) && !rmdir(path));
  puts("PASS: private JPlag history, canonical IDs, process locking, atomic recovery and malformed/symlink rejection");
  return 0;
}
