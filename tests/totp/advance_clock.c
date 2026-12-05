/* Test-only monotonic-clock offset, confined to the disposable daemon. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <time.h>
#include <unistd.h>

int
clock_gettime(clockid_t clock_id, struct timespec *value)
{
  static int (*real_clock_gettime)(clockid_t, struct timespec *);
  if (!real_clock_gettime) real_clock_gettime = dlsym(RTLD_NEXT, "clock_gettime");
  int result = real_clock_gettime(clock_id, value);
  if (!result && clock_id == CLOCK_MONOTONIC) {
    int fd = open("/fixture/advance-clock", O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd >= 0) { value->tv_sec += 181; close(fd); }
  }
  return result;
}
