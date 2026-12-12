# Windows 1 · execution time and task ownership

[Paper](../research/execution-state.md) · [中文全文](../research/execution-state.zh-CN.md) · [Raw observations](windows-1.json) · [Runner](windows.py)

## Run and check

Use Linux, Python 3.12, a readable /proc child stat and schedstat, and an ordinary account. Run from the repository root. No scheduler changes or privileges are required.

```sh
python3 -m benchmark.windows --blocks 24 --seed 42 > replication.json
python3 -c 'import json; print(json.load(open("replication.json"))["summary"])'
python3 attribution.py < benchmark/example-window.json
```

The example window spans 10 ms of a single thread CPU clock. Build consumes 3 ms plus 4 ms on retry, review consumes 2 ms, and 1 ms remains unassigned. The tool takes one JSON object via stdin. All clock values are nonnegative integer CPU nanoseconds on the same origin. Use a unique worker instance per thread lifetime. Each slice is a half-open interval. Event identifiers are unique only within a window. Identical replay of accounting fields is ignored. Missing slices become gaps. Nested or overlapping intervals, conflicting keys and mixed workers are errors. Do not add task totals and their attempt breakdown together.

## Protocol

The final exploratory run used Linux 6.18.64, x86-64, Python 3.12.16, 100 clock ticks/s, 24 blocks and seed 42. A preliminary two-counter trial motivated adding schedstat. Only the final three-counter run is reported. There is no preregistration or statistical significance claim.

Each block starts a fresh single-threaded child. After a handshake, the parent issues four commands in shuffled order. Targets 5, 20 and 55 burn approximately that many milliseconds of thread CPU. Target 0 sleeps for 15 ms. After each command the child reports its process CPU clock in ns and waits for another command. The parent reads the child stat (fields 14+15), its own waited-child stat (16+17) and the child's leader schedstat (first field). These reads are sequential. The next command follows the reads.

For each counter compute the absolute difference between its increment and the reported process-clock increment, in milliseconds. Average across all 96 intervals. Each live or waited tick represents 1000 / ticks_per_second ms. The post-wait field includes startup and exit, outside the intervals. It is not a reference total for the four commands.

| Target CPU ms | stat mean absolute difference (ms) | schedstat mean absolute difference (ms) |
|---:|---:|---:|
| sleep | 0.0785 | 0.0171 |
| 5 | 5.4287 | 0.0219 |
| 20 | 3.3890 | 0.0295 |
| 55 | 5.0103 | 0.0223 |
| all | 3.4766 | 0.0227 |

Waited-child increments were zero in every interval, yielding a mean absolute difference of 20.0600 ms. Clocks may share accounting paths. The protocol includes reporting overhead and does not measure asynchronous sampling, live subtree coverage or scheduler performance.

Each block also schedules two labels twice each in random order on one Python thread. One randomly chosen label receives 9 ms per slice, the other 1 ms. A further 2 ms and instrumentation gaps remain unlabelled. The worker clock is normalized to zero. The heavier share uses only attributed CPU as denominator. Equal-split error is that share minus 50 percentage points. Unknown share uses the entire window. Report medians over blocks. These are constructed demands, not a representative traffic sample.

The package reports only sampled counters. This benchmark supplies explicit boundaries and ownership independently. The package does not infer slices or collect arbitrary child threads. Read [operational limits](../deploy/README.md) before using telemetry.
