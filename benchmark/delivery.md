# Delivery 1 · capability checks and locked replay

[中文论文](../research/capability-delivery.zh-CN.md) · [English brief](../research/capability-delivery.md) · [Raw data](delivery-1.json) · [Implementation](../deploy/delivery.py)

## Scope and prerequisites

Run from the root of a trusted checkout as a non-root user. Use Linux, Python 3.12, /usr/bin/readelf and a hosted C11 compiler at /usr/bin/cc, /usr/bin/clang or /usr/bin/gcc. The full benchmark needs working dynamic and static system libraries and an executable temporary directory. No network, package installation or resource-control privileges are used. The target is the repository's native kernel/test_policy.c with policy.h. It does not build or load BPF.

## Record and replay

```sh
set -eu
out=$(mktemp -d)
python3 -m deploy.delivery --record "$out/plan.json"
python3 -m deploy.delivery --replay "$out/plan.json"
python3 -m deploy.delivery --contract deploy/contracts/static.json
python3 -m unittest test_delivery -v
python3 -m benchmark.delivery > "$out/run.json"
```

Keep the generated plan with its reviewed source revision. The output path must be new. Replaying a lock requires passing the same contract if a nondefault contract was recorded. The local policy flag --allow-linkage accepts dynamic, static or either. The bundled [default](../deploy/contracts/policy.json) accepts either mode under a 2 MiB file limit. The [static example](../deploy/contracts/static.json) cannot be satisfied when the local policy requires dynamic linkage.

The CLI admits one predefined task. It does not run commands from a JSON file. It enumerates configured system drivers in order, deduplicates resolved paths and tries dynamic before static when both are allowed. A small C11 probe is compiled, checked and executed. The target is compiled separately. GNU readelf checks for both INTERP and NEEDED on the dynamic path and their absence on the static path. This check is specific to the test executable. Size and locked artifact digest are checked before the target runs. Probe and compiler processes may have already executed. A failed target or mismatched acceptance output is never retried automatically.

The normal exit code is 0. Launch or input rejection and record I/O errors use 78. A target failure or acceptance mismatch uses 1. Consult diagnostics to distinguish lock write failure after execution from admission failure. The lock records selected inputs and executable hash. Trust the lock source separately. It is unsigned, omits transitive dependencies and is not a sandbox, package installer, snapshot or cache. Roll back by reverting the selected source and lock together or invoking the original native test directly with make -C kernel test clean.

## Size boundary and failure cases

The following independent check reproduces the file-size contrast on the measured host. On a different host compare the actual sizes before expecting the same result.

```sh
python3 - <<'PY'
from deploy import delivery as d
spec = dict(d.read(d.DEFAULT), max_executable_bytes=65536)
for mode in ('dynamic', 'static'):
    try:
        result = d.resolve(spec, allow=mode)
        print(mode, result['lock']['artifact'])
    except d.Rejected as error:
        print(mode, error)
PY
```

Expected on the original host: dynamic 16,096 bytes, static 793,664 bytes rejected before target execution. Unit tests separately exercise changed pin fields, input changes, policy conflict, unavailable toolchains, incompatible C99 driver where installed, budget failure, invalid manifest data and post-execution acceptance failure.

## Timed comparison

Debian 13 x86-64, Linux 6.18.64, GCC 14.2.0, GNU readelf 2.44, Python 3.12.16. Per mode the driver first resolves a plan and discards one warm-up per arm. It runs 16 randomized blocks with seed 42 in each mode. Dynamic blocks precede static blocks. The timed region is an in-process Python function call, including temporary workspace creation and cleanup. CLI startup and lock file serialization are excluded. Data preserve execution order within each block.

- Direct uses the preselected driver and flags, copies both sources, builds, hashes the binary, runs it and checks exit status and output.
- Resolve additionally selects a permitted implementation, hashes inputs and tools, probes, inspects ELF metadata and checks size.
- Replay follows the resolution path constrained by the recorded binding and artifact hash. It rebuilds the target.

| Link mode | Measured runs | Direct median ms | Resolve median ms | Replay median ms | Paired resolve − direct ms | Paired replay − direct ms |
|---|---:|---:|---:|---:|---:|---:|
| Dynamic | 48 | 41.445 | 91.144 | 85.327 | +50.521 | +43.981 |
| Static | 48 | 66.263 | 142.849 | 136.796 | +67.529 | +74.295 |

Subtract within each block before taking medians. Failures abort the comparison. Preserve failure reports separately. All 96 timed target runs passed on the recorded host. Shared host load was uncontrolled. The study measures the full validation path on a tiny build, not the effect of a single syscall, the value of validation at fleet scale or the footprint of a full deployment.
