// SPDX-License-Identifier: MIT
// Optional, unprivileged pre-exec gate for observation. No PATH or shell lookup.
#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

int main(int argc, char **argv)
{
    if (argc < 3 || argv[2][0] != '/')
        return 125;

    char *end;
    errno = 0;
    long fd = strtol(argv[1], &end, 10);
    if (errno || end == argv[1] || *end || fd < 0 || fd > INT_MAX)
        return 125;

    char token;
    ssize_t count;
    do {
        count = read((int)fd, &token, 1);
    } while (count < 0 && errno == EINTR);
    if (close((int)fd) != 0 || count != 1 || token != 'x')
        return 125;

    execv(argv[2], &argv[2]);
    int status = errno == ENOENT ? 127 : 126;
    perror("axiom gate: execv");
    return status;
}
