# Observation-only lab deployment

**Scope** — one supervised, trusted, short-lived Linux command under an ordinary account in a disposable environment. This is a packaging and integration test. The launcher changes the process tree, file descriptors, output routing and timing. Do not wrap a live service.

## Stage and verify

From a reviewed checkout with Python 3.12, Make and a C11 compiler, use a fresh directory for each build.

```sh
set -eu
make check
stage=$(mktemp -d)
python3 deploy/build.py "$stage/observe.pyz" > "$stage/SHA256SUMS"
sha256sum -c "$stage/SHA256SUMS"
python3 -I "$stage/observe.pyz" -- python3 demo_runtime.py > "$stage/events.jsonl"
python3 - "$stage/events.jsonl" <<'PY'
import json, sys
with open(sys.argv[1]) as f:
    events = [json.loads(line) for line in f]
if [e['phase'] for e in events] != ['plan','compile','test','wait','compile','done']:
    raise SystemExit('phase mismatch')
if not all(e['backend'] == 'Observe' and e['applied'] == {} for e in events):
    raise SystemExit('unexpected control path')
print('observation check passed')
PY
```

The SHA-256 digest detects changes relative to a trusted build record. It is not a publisher signature. The launcher bundles the controller, runtime and MIT license. Supply the workload and its dependencies separately. The demo imports runtime.py from the checkout. The build requires a new output path. Root execution is refused. There is no network listener or backend selector in this entry point.

## Event contract

The child writes one UTF-8 JSON object per line to the inherited descriptor named by AXIOM_EVENT_FD, for example `{"phase":"wait"}` followed by a newline. Allowed labels are plan, compile, test and wait. The launcher emits an initial plan and a terminal done or failed. Applications without instrumentation provide only lifecycle events. Keep messages under 1,024 bytes. There is no acknowledgment or reliable final drain.

Standard output carries JSON lines. Child output goes to standard error together with diagnostics. Record these separately and redact before sharing. CPU time and resident memory samples may be missing. The launcher returns the child's ordinary exit code or 128 plus signal number for a signaled child when the launcher survives.

## CPU counters

When telemetry is available, cpu_seconds is cumulative process CPU time and waited_children_cpu_seconds is cumulative CPU time propagated from waited-for children. Both fields include user and system time in seconds, at clock-tick resolution. The latter excludes live children and can become visible after the work occurred. Do not add it to a control-group total. Terminal telemetry can be null. Consumers with a strict schema should allow the new field before updating. See [accounting limits](../benchmark/accounting.md).

The optional leader_sched_cpu_ns field reports cumulative scheduled CPU nanoseconds for the managed process leader only, via Linux schedstat. It is null if unavailable. It overlaps process CPU time and must never be added to it. This adds a procfs read per sample. Its overhead under load is unmeasured. No child discovery or request attribution occurs automatically. The separate [offline tool](../benchmark/windows.md) needs exclusive labelled intervals from the workload.

## Stop and roll back

1. Compare exit code and workload output to a direct run. Stop on changed results, missing phases, abnormal duration, log blockage or leftover processes.
2. Stop scheduling wrapped jobs. Revert the launch command to the saved direct command. Use the external supervisor to stop the entire isolated job if needed. The launcher cannot guarantee descendant cleanup or signal forwarding.
3. Verify no descendants remain and replay a known direct job. Confirm output, duration and resource settings. Retain sanitized evidence and the build digest. No scheduler module or system service is installed.

Before a limited rollout, implement and test the [engineering gates](../ROADMAP.md). Never grant privileges to work around a failed check.
