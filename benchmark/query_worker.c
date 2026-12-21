/* SPDX-License-Identifier: MIT */
/* Six independent databases. One 3 KiB record per 4 KiB leaf page. */
#define _GNU_SOURCE
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sqlite3.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <time.h>
#include "samples.h"

enum { ROWS = 6144, HOLD = 24*1024*1024 };
static sqlite3 *db;
static void check(int code) {
    if (code != SQLITE_OK) {
        fprintf(stderr, "SQLite error %d\n", code);
        exit(2);
    }
}
static void sql(const char *text) {
    check(sqlite3_exec(db, text, NULL, NULL, NULL));
}
static long long now(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t)) abort();
    return (long long)t.tv_sec * 1000000 + t.tv_nsec / 1000;
}
int main(void) {
    volatile unsigned char *hold = mmap(NULL, HOLD, PROT_READ|PROT_WRITE,
                                        MAP_PRIVATE|MAP_ANONYMOUS, -1, 0);
    if (hold == MAP_FAILED) return 3;
    for (size_t i = 0; i < HOLD; i += 4096) hold[i] = 23;
    check(sqlite3_open("events.db", &db));
    sql("PRAGMA page_size=4096; PRAGMA cache_size=32; PRAGMA mmap_size=0;"
        "CREATE TABLE events(us INTEGER NOT NULL,payload BLOB); BEGIN");
    sqlite3_stmt *s;
    check(sqlite3_prepare_v2(db, "INSERT INTO events VALUES(?,zeroblob(3072))", -1, &s, NULL));
    for (int i = 0; i < ROWS; i++) {
        check(sqlite3_bind_int(s, 1, samples[i]));
        if (sqlite3_step(s) != SQLITE_DONE) return 4;
        check(sqlite3_reset(s));
    }
    check(sqlite3_finalize(s));
    sql("COMMIT; PRAGMA query_only=ON");
    struct stat st;
    if (stat("events.db", &st) || st.st_size < HOLD || st.st_size > HOLD+262144) return 5;
    check(sqlite3_prepare_v2(db, "SELECT count(*),sum(us),max(us) FROM events WHERE rowid<=?",
                             -1, &s, NULL));
    setvbuf(stdout, NULL, _IONBF, 0);
    printf("ready %ld\n", (long)st.st_size);
    int n;
    while (scanf("%d", &n) == 1) {
        if (n <= 0 || n > ROWS) return 6;
        check(sqlite3_bind_int(s, 1, n));
        long long start = now();
        if (sqlite3_step(s) != SQLITE_ROW) return 7;
        int count = sqlite3_column_int(s, 0), sum = sqlite3_column_int(s, 1);
        int peak = sqlite3_column_int(s, 2);
        if (sqlite3_step(s) != SQLITE_DONE) return 8;
        check(sqlite3_reset(s));
        if (hold[0] != 23) return 9;
        printf("%lld %lld %d %d %d\n", start, now(), count, sum, peak);
    }
    check(sqlite3_finalize(s));
    check(sqlite3_close(db));
    return 0;
}
