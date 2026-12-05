/* Fault injection for the disposable VM; never installed with Ejudge. */

#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>

int
open(const char *path, int flags, ...)
{
    int (*real_open)(const char *, int, ...) = dlsym(RTLD_NEXT, "open");
    if (getenv("EJUDGE_TEST_HIDE_CGROUP_KILL") && strstr(path, "/cgroup.kill")) {
        errno = ENOENT;
        return -1;
    }
    if (!getenv("EJUDGE_TEST_HIDE_CGROUP_KILL")
        && (flags & O_ACCMODE) == O_WRONLY && strstr(path, "/ejudge/")
        && strstr(path, "/cgroup.procs")) {
        errno = EACCES;
        return -1;
    }
    mode_t mode = 0;
    if (flags & O_CREAT) {
        va_list args;
        va_start(args, flags);
        mode = va_arg(args, mode_t);
        va_end(args);
    }
    return real_open(path, flags, mode);
}
