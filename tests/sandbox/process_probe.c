/* Finite process and thread probes for a disposable, constrained Linux VM. */

#include <errno.h>
#include <pthread.h>
#include <stdio.h>
#include <string.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>

static void *
thread_main(void *data)
{
    (void) data;
    usleep(500000);
    return NULL;
}

int
main(int argc, char **argv)
{
    if (argc != 2) return 2;
    int count = 0;
    int error = 0;
    if (!strcmp(argv[1], "threads")) {
        pthread_t threads[64];
        for (; count < 64; ++count) {
            error = pthread_create(&threads[count], NULL, thread_main, NULL);
            if (error) break;
        }
        for (int i = 0; i < count; ++i) {
            if (pthread_join(threads[i], NULL)) return 3;
        }
    } else if (!strcmp(argv[1], "processes")) {
        for (; count < 64; ++count) {
            pid_t pid = fork();
            if (pid < 0) {
                error = errno;
                break;
            }
            if (!pid) {
                usleep(500000);
                _exit(0);
            }
        }
        for (int i = 0; i < count; ++i) {
            int status;
            if (wait(&status) < 0 || !WIFEXITED(status) || WEXITSTATUS(status)) return 4;
        }
    } else if (!strcmp(argv[1], "wait")) {
        usleep(900000);
        puts("OK");
        return 0;
    } else if (!strcmp(argv[1], "orphan")) {
        pid_t pid = fork();
        if (pid < 0) return 5;
        if (!pid) {
            usleep(1500000);
            _exit(0);
        }
        printf("orphan=%d\n", (int) pid);
        return 0;
    } else {
        return 2;
    }
    printf("created=%d error=%d uid=%d\n", count, error, (int) getuid());
    return 0;
}
