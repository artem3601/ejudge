/* All probes have finite bounds and run only in the disposable test VM. */

#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

int
main(int argc, char **argv)
{
    if (argc != 2) return 2;
    if (!strcmp(argv[1], "memory")) {
        volatile unsigned char *blocks[64];
        for (int i = 0; i < 64; ++i) {
            blocks[i] = malloc(1048576);
            if (!blocks[i]) return 3;
            for (int j = 0; j < 1048576; j += 4096) blocks[i][j] = 1;
        }
        for (int i = 0; i < 64; ++i) free((void *) blocks[i]);
    } else if (!strcmp(argv[1], "cpu")) {
        struct timespec start, now;
        clock_gettime(CLOCK_MONOTONIC, &start);
        do {
            clock_gettime(CLOCK_MONOTONIC, &now);
        } while ((now.tv_sec - start.tv_sec) * 1000000000LL
                 + now.tv_nsec - start.tv_nsec < 500000000LL);
    } else if (!strcmp(argv[1], "files")) {
        int descriptors[64];
        int count = 0;
        while (count < 64 && (descriptors[count] = open("/dev/null", O_RDONLY)) >= 0) ++count;
        printf("opened=%d\n", count);
        while (count > 0) close(descriptors[--count]);
        return 0;
    } else if (!strcmp(argv[1], "output")) {
        char buf[4096];
        memset(buf, 'a', sizeof(buf));
        for (int i = 0; i < 256; ++i) {
            if (write(1, buf, sizeof(buf)) != sizeof(buf)) return 4;
        }
    } else {
        return 2;
    }
    puts("OK");
    return 0;
}
