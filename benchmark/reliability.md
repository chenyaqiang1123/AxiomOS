# Observer reliability · before and after

[Raw observations](reliability-1.json) · [Driver](reliability.py) · [Regression checks](../test_reliability.py) · [Deployment guide](../deploy/README.md)

On Linux x86-64, the same driver exercised [baseline bed9858](https://github.com/chenyaqiang1123/AxiomOS/tree/bed98581e698bf5ad4bee58216b0b8c4bf7748a9) and the revised source launcher. Both used the observe backend. The two source trees were run sequentially. This is a functional regression test. Counts can vary with exit timing.

| Probe | Baseline | Revised |
|---|---:|---:|
| 24 one-message runs, records received | 24 / 24 | 24 / 24 |
| 24 bursts of 32 messages, records received | 26 / 768 | 768 / 768 |
| Business command reaches marker after a 1025-byte unterminated frame | no | yes |
| Malformed frame rejections in that case | 0 | 1 |
| CLI status for a child terminating itself with SIGTERM | 241 | 143 |
| Usage record at signal exit | absent | present |

Each burst writes complete test messages once and immediately exits. Counts are observations, not guarantees of lossless delivery. The oversized frame test waits 200 ms before creating a marker. The old observer failed before the marker. Separate tests verify resynchronization, invalid bytes, an open second writer, bounded draining, signal handling, resource-control races, output routing and control rollback.

## Reproduction

Run from a trusted full Git checkout on Linux. The baseline must be locally available. These commands use a separate temporary directory and leave the current source untouched.

```sh
set -eu
base=$(mktemp -d)
git archive bed98581e698bf5ad4bee58216b0b8c4bf7748a9 | tar -xf - -C "$base"
python3 -m benchmark.reliability "$base" > local-reliability.json
python3 -m unittest test_reliability -v
```

The historical reviewer script printed the last stderr line unconditionally and stopped when the repaired launcher produced no error. This driver tolerates empty stderr and records the exit state, completion marker, rejected count and all per-trial counts. It does not measure production loss rates or validate a cgroup hierarchy.
