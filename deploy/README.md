# Observation-only lab deployment

**Scope** — one supervised, trusted, short-lived Linux command under an ordinary account in a disposable environment. This is a packaging and integration test. The launcher changes the process tree, file descriptors, output routing and timing. Do not wrap a live service.

## Separate native task experiment

The [capability resolver and locked replay guide](../benchmark/delivery.md) covers one native C test. That experiment is a separate developer tool and does not ship in the observation packages.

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

The SHA-256 digest detects changes relative to a trusted build record. It is not a publisher signature. The launcher bundles the observation entry point, lifecycle core, selected collectors, profile and MIT license. Supply the workload and its dependencies separately. The demo imports runtime.py from the checkout. The build requires a new output path. Root execution is refused. There is no network listener or backend selector in this entry point.

## Choose a build profile

The default is portable. Only trusted workloads in a supervised lab are supported.

| File in [profiles](profiles) | Process stat | Leader schedstat |
|---|---|---|
| events.json | excluded | excluded |
| process.json | required | excluded |
| diagnostic.json | required | required |
| portable.json | optional | optional |

```sh
stage=$(mktemp -d)
python3 deploy/build.py --profile deploy/profiles/process.json "$stage/process.pyz"
python3 -I "$stage/process.pyz" --describe
python3 -I "$stage/process.pyz" -- python3 demo_runtime.py
```

Version 1 accepts exactly version, required and optional. The last two fields are disjoint lists containing process or leader. Unknown names, duplicates and extra keys are rejected. Excluded modules are absent. The observation artifacts omit control backends. The source CLI remains separate and still defaults to affinity.

The descriptor reports configuration only. On initial plan the launcher reads counters from the bootstrap child before releasing the workload. A missing required reading stops the launch with exit code 78 and a diagnostic on stderr. A workload can also exit 78, so inspect the message and stream. Optional gaps appear under telemetry.unavailable. Later loss after launch is also reported as unavailable, including for initially required collectors. The launcher does not terminate a running job solely for a lost sample. An event-only package and terminal events emit null telemetry. The bootstrap check cannot predict permissions after exec or guarantee continuous visibility.

Roll out by keeping each artifact and trusted digest under a separate path. Switch new jobs only. To undo a change, restore the previous command path or run directly. No hot replacement is implemented. See the [measurement protocol](../benchmark/composition.md).

## Event contract

The child writes one UTF-8 JSON object per line to the inherited descriptor named by AXIOM_EVENT_FD, for example `{"phase":"wait"}` followed by a newline. Allowed labels are plan, compile, test and wait. The launcher emits an initial plan and a terminal done or failed. Applications without instrumentation provide only lifecycle events. Each line may contain up to 1,024 bytes before the newline. Oversized input is discarded through the next newline and counted once. An incomplete final line is rejected only at EOF. When the reader reaches its limit or another writer is open, stream.tail_bytes reports an unfinished fragment separately. No sender acknowledgment or final sender sequence number is available.

A frame can include [optional v1 hints](../research/hints.md), for example `{"phase":"wait","hints":{"version":1,"dependency":"local_child","local_compute_expected":true}}`. Supply at least one field beyond version. Unknown hint keys or invalid values reject the frame. Hints are unverified observations. Backends continue to use the phase alone. Explicitly select observe for experiments. Rebuild older packages before collecting hints.

By default stdout carries JSON lines and child output goes to stderr together with diagnostics. Pass --event-log with a new file path before the command separator to keep the workload's stdout and stderr intact. The launcher creates a private file with exclusive creation and mode 0600 subject to umask. A pre-existing file prevents launch. A write error during execution disables further logging. A blocked sink can still stall supervision. Do not infer stream completeness from a successful exit. Redact logs before sharing.

```sh
python3 runtime.py --backend observe --event-log results.jsonl -- python3 demo_runtime.py
```

The initial plan samples the launcher before command execution (sample_scope=pre_exec). Do not use its RSS as the application baseline. Later live reads have sample_scope=live_process. The terminal record includes the signed subprocess returncode and a stream summary. received counts valid child frames, late counts valid frames processed after confirmed exit, and rejected counts invalid records. An exit drain reads immediately available bytes without waiting for other writers, at most 256 KiB after the current chunk. The state is eof, writer_open or limit. None certifies sender-side delivery. Late frames carry late=true, no resource writes and null telemetry. Their timestamps are observation times. A writer can be a descendant and origin is not authenticated.

The source runner and packages with process collection include terminal usage from Linux wait4. user_seconds and system_seconds are cumulative CPU charges. max_rss_kib is a peak in KiB. These values cover the bootstrap and the child with OS-accounted waited work. Do not add this to earlier cumulative samples or interpret it as a live process-tree total. Packages without process collection omit usage. CPU time and resident memory samples may be missing. The launcher returns the child's ordinary exit code or 128 plus signal number for a signaled child when the launcher survives.

## Direct-child exit observation

The source and packaged launchers default to auto. They try to register a process file descriptor (pidfd) alongside the event pipe before opening the launch gate. Unsupported or policy-denied pidfd operation falls back to checking the process between pipe waits with a 50 ms timeout. Unexpected failures such as file descriptor exhaustion propagate before the command is released. Explicit pidfd mode requires support. Explicit poll mode restores the periodic path.

```sh
python3 runtime.py --backend observe --exit-mode auto -- python3 demo_runtime.py
python3 runtime.py --backend observe --exit-mode poll -- python3 demo_runtime.py
```

For a newly rebuilt package place the same --exit-mode option before the command separator. Previously built packages must be rebuilt to use this option. The additional descriptor is closed on return and error. A closed event pipe does not mark the command successful. The launcher still waits for the direct child. If both exit and pipe data are ready, the process is reaped first and the bounded drain follows. Neither mode guarantees a task tree is empty or that remote work has completed. Keep an external supervisor for cancellation and cleanup. See the [exit study](../benchmark/exit-watch.md).

## CPU counters

When telemetry is available, cpu_seconds is cumulative process CPU time and waited_children_cpu_seconds is cumulative CPU time propagated from waited-for children. Both fields include user and system time in seconds, at clock-tick resolution. The latter excludes live children and can become visible after the work occurred. Do not add it to a control-group total. Terminal telemetry remains null because there is no live process sample. Consumers with a strict schema should allow the new field before updating. See [accounting limits](../benchmark/accounting.md).

The optional leader_sched_cpu_ns field reports cumulative scheduled CPU nanoseconds for the managed process leader only, via Linux schedstat. It is null if unavailable. It overlaps process CPU time and must never be added to it. This adds a procfs read per sample. Its overhead under load is unmeasured. No child discovery or request attribution occurs automatically. The separate [offline tool](../benchmark/windows.md) needs exclusive labelled intervals from the workload.

## Stop and roll back

1. Compare exit code and workload output to a direct run. Stop on changed results, missing phases, abnormal duration, log blockage or leftover processes.
2. Stop scheduling wrapped jobs. Revert the launch command to the saved direct command. Use the external supervisor to stop the entire isolated job if needed. The launcher cannot guarantee descendant cleanup or signal forwarding.
3. Verify no descendants remain and replay a known direct job. Confirm output, duration and resource settings. Retain sanitized evidence and the build digest. No scheduler module or system service is installed.

Before a limited rollout, implement and test the [engineering gates](../ROADMAP.md). Never grant privileges to work around a failed check.

## Reusing a Python caller and an optional native gate

For one trusted command at a time, an existing Linux Python process can call the source API. The caller must own child reaping. Use a fresh log path on every invocation. There is no daemon. Do not run the caller as root. The example builds a temporary, unprivileged executable from reviewed source and uses the same event pipe, pre-exec watch and initial sample as the default path.

```sh
set -eu
stage=$(mktemp -d)
cc -std=c11 -O2 -Wall -Wextra -Werror native/gate.c -o "$stage/gate"
python3 - "$stage" <<'PY'
from pathlib import Path
import sys
from runtime import observe_command
stage = Path(sys.argv[1]).resolve()
command = [sys.executable, "demo_runtime.py"]
rc = observe_command(command, stage / "embedded.jsonl", native_gate=stage / "gate")
if rc != 0:
    raise SystemExit(f"command returned {rc}")
PY
python3 runtime.py --backend observe --native-gate "$stage/gate" \
  --event-log "$stage/cli.jsonl" -- "$(command -v python3)" demo_runtime.py
```

The source CLI accepts this option with each backend. Use --backend observe to avoid control writes. It executes the supplied binary as the current user. Use trusted absolute paths for the gate and target executable. The C gate waits for the release byte and calls execv without shell or PATH lookup. A failed release returns 125, a missing executable 127, and other exec failures 126. Commands may also return those codes. The API returns a signed subprocess status, including negative signal numbers. The CLI maps signals to 128 plus the signal number. A successful exit does not certify log completeness.

To revert, omit native_gate or --native-gate and use a new log. For complete rollback, call the saved direct command. Existing zipapps retain their Python gate. The initial process sample covers the launcher and may differ across gates. Compare results with the [launch study](../benchmark/launch-cost.md) and [delegated accounting check](../benchmark/tree-window.md).
