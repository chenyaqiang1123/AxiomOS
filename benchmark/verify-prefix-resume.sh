#!/bin/bash
# Run as a single command from the repository root. Fail on any failed stage.
set -eu
out=$(mktemp)
trap 'rm -f -- "$out"' EXIT
(
    ulimit -v 524288
    ulimit -f 1024
    timeout 60s python3 -m benchmark.prefix_resume > "$out"
)
cmp "$out" benchmark/prefix-resume-results.jsonl
python3 -m unittest -v test_prefix_resume test_prefix_review
