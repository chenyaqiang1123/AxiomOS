# Exit watch 1 · process identity and supervision cost

[中文论文](../research/kernel-boundary.zh-CN.md) · [English brief](../research/kernel-boundary.md) · [Driver](exit_watch.py) · [Raw records](exit-watch-1.json) · [Operational guide](../deploy/README.md)

## Reproduce

Use a trusted Linux checkout, ordinary user, Python 3.12 and a host supporting pidfd_open and descriptor polling. The comparison forces both observation modes. If pidfd is unavailable, keep the error report. Do not relabel a fallback run as pidfd.

```sh
python3 -m unittest test_exit_watch -v
python3 -m benchmark.exit_watch --blocks 32 --seed 42 > local-exit.json
python3 -c 'import json; print(json.load(open("local-exit.json"))["summary"])'
```

Reference host: Linux 6.18.64, x86-64, Python 3.12.16. Each path gets one discarded warm-up. Each block shuffles four exit fixtures and three launches. There are 224 measured child runs across 32 blocks. JSON object order within each block records run order. Elapsed values use the monotonic clock in nanoseconds. No affinity, CPU isolation or governor settings were imposed.

## A. Exit observation

The driver starts a single process with an event pipe and separate standard I/O for the handshake. The child reports readiness and blocks. The parent registers the watch, releases the child and waits. The child sleeps 12 ms, takes a timestamp, writes it to stdout and exits via os._exit. No phase messages are sent.

- Normal closes the parent's copy of the event writer before release. Child exit closes the final writer.
- Held retains a copy in the parent until after wait. This reproduces a descriptor condition without a lingering descendant. A separate unit test verifies the behavior with a live second process.
- Poll waits for pipe readability with a 50 ms timeout, checking the process between waits. It can wake much earlier on EOF.
- Pidfd registers pipe and process readiness together. Both paths call wait to collect the direct child's result.

work_ns spans release to the child's timestamp. tail_ns spans that timestamp to completion of the parent's wait. It includes the final timestamp write, kernel exit processing and parent scheduling. The fixture omits command startup and teardown of the observer. Never interpret the result as pure kernel service time.

| Condition | Poll median ms | Pidfd median ms | Median paired pidfd minus poll ms | Pidfd faster |
|---|---:|---:|---:|---:|
| Normal | 0.2526 | 0.2550 | +0.0034 | 15/32 |
| Held | 37.9201 | 0.2511 | −37.6454 | 32/32 |

The held result depends on the workload duration relative to a timeout and on event traffic. The fixture does not estimate the frequency of held pipes in a fleet. No comparison against shorter polling periods or power use was made.

## B. Entry and end-to-end time

The already running driver launches the same isolated Python command directly or via the in-process supervision API with periodic or pidfd observation. The supervised paths launch a bootstrap interpreter, wait at a gate and exec the target. No collector is enabled. The command timestamps entry after imports, writes the timestamp to a file in a temporary directory and exits. The total includes the write and wait. The driver reads the file outside the timed interval.

| Launch | Median entry ms | Median total ms | Paired entry difference vs direct ms |
|---|---:|---:|---:|
| Direct | 10.2718 | 10.5886 | — |
| Poll | 21.7080 | 22.0995 | +10.6229 |
| Pidfd | 22.1999 | 22.5215 | +11.2903 |

Paired differences are calculated within each block before taking medians. A and B use different commands and boundaries. Do not combine their medians into an estimated net speedup. The work does not measure spawned process trees, real agent traffic, or a fresh interpreter loading a zipapp.
