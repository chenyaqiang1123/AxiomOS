/* SPDX-License-Identifier: MIT */
/* Disposable working set. No external data or paths. */
#define _GNU_SOURCE
#include <fcntl.h>
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <time.h>
#include <unistd.h>

enum { REGION = 24 * 1024 * 1024, HOT = 3 * 1024 * 1024 };

static int64_t micros(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t)) abort();
    return (int64_t)t.tv_sec * 1000000 + t.tv_nsec / 1000;
}

static uint64_t word(size_t i, uint64_t key) {
    return (i * UINT64_C(11400714819323198485)) ^ key;
}

static int scan(uint64_t *a, uint64_t *f, size_t bytes, int fill) {
    for (size_t i = 0; i < bytes / sizeof(*a); ++i) {
        uint64_t x = word(i, 0x5a5a), y = word(i, 0xa5a5);
        if (fill) {
            a[i] = x;
            f[i] = y;
        } else if (a[i] != x || f[i] != y) {
            return 1;
        }
    }
    return 0;
}

/* The worker owns both mappings. Query residency before the first scan. */
static long present(void *ptr) {
    unsigned char vec[REGION / 4096];
    long page = sysconf(_SC_PAGESIZE);
    if (page < 4096 || REGION % page || mincore(ptr, REGION, vec)) return -1;
    long bytes = 0;
    for (long j = 0; j < REGION / page; j++) bytes += (vec[j] & 1) * page;
    return bytes;
}

int main(void) {
    int fd = open("payload", O_CREAT | O_EXCL | O_RDWR, 0600);
    if (fd < 0 || unlink("payload") || ftruncate(fd, REGION)) return 2;
    uint64_t *a = mmap(NULL, REGION, PROT_READ | PROT_WRITE,
                       MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    uint64_t *f = mmap(NULL, REGION, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (a == MAP_FAILED || f == MAP_FAILED || close(fd)) return 3;
    if (scan(a, f, REGION, 1) || msync(f, REGION, MS_SYNC)) return 4;
    setvbuf(stdout, NULL, _IONBF, 0);
    printf("%" PRIuPTR " %" PRIuPTR "\n", (uintptr_t)a, (uintptr_t)f);
    for (;;) {
        int c = getchar();
        if (c == EOF || c == 'q') break;
        if (c != 'h' && c != 'f' && c != 'm') return 5;
        if (c == 'm') {
            long x = present(a), y = present(f);
            if (x < 0 || y < 0) return 9;
            printf("%ld %ld ", x, y);
            c = 'h';
        }
        struct rusage before, after;
        if (getrusage(RUSAGE_SELF, &before)) return 6;
        int64_t start = micros();
        size_t bytes = c == 'h' ? HOT : REGION;
        if (scan(a, f, bytes, 0)) return 7;
        int64_t end = micros();
        if (getrusage(RUSAGE_SELF, &after)) return 8;
        printf("%zu %" PRId64 " %" PRId64 " %ld %ld\n", 2 * bytes, start, end,
               after.ru_minflt - before.ru_minflt, after.ru_majflt - before.ru_majflt);
    }
    return 0;
}
