#!/bin/sh
# Constant fixture. No external command, flag, filename or source is accepted.
set -eu
LC_ALL=C
export LC_ALL
prev=
saved=
echo ready
while read -r op cmd rev; do
    case "$op" in
        quit) exit 0 ;;
        reset) prev=; saved=; echo reset; continue ;;
        build|cache) ;;
        *) exit 2 ;;
    esac
    case "$cmd" in ''|*[!0-9]*) exit 3 ;; esac
    case "$rev" in ''|*[!0-9]*) exit 3 ;; esac
    test "$cmd" -lt 65536 && test "$rev" -lt 65536 || exit 4
    cat /seed.i > unit.i
    printf '\nconst unsigned axiom_build[2] = {%s,%s};\n' "$cmd" "$rev" >> unit.i
    hit=0
    if test "$op" = cache; then
        key=$(sha256sum unit.i)
        if test "$key" = "$prev"; then
            hit=1
        fi
        prev=$key
    else
        prev=
    fi
    if test "$hit" = 0; then
        cc1 -quiet -fpreprocessed -O2 unit.i -o unit.s
        as unit.s -o unit.o
    fi
    answer=$(sha256sum unit.o)
    if test "$hit" = 1; then
        test "$answer" = "$saved" || exit 5
    fi
    saved=$answer
    printf '%s %s\n' "$hit" "${answer%% *}"
done
