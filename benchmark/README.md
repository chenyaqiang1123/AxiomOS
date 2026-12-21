# Pilot 1 · cost of cooperative phase reporting

[SQLite range queries under a shared cap](query.md) · [Initial design](query-plan.md) · [Balanced replication](query-balanced-plan.md)

[Native build state reuse](build-state.md) · [Initial protocol](build-state-plan.md) · [Admission follow-up](build-hold-plan.md)

[Live SQLite range refinement](live.md) · [IPC and timeout protocol](live-plan.md)

[Contention and weight timing](onset.md) · [Pre-measurement plan](onset-plan.md)

[Agent command recurrence and sandbox replay](tool-replay.md) · [Paired engine comparison](agent-api-plan.md)

[CPU weight study](weights.md) · [Pre-measurement plan](weights-plan.md) · [Equal-budget placement](equal-budget.md)

[Multi-file zlib cache experiment](density.md) · [Initial plan](density-plan.md) · [Admission and subset controls](density-followup.md)

[Observation launch cost](launch-cost.md) · [Task-tree CPU before and after reap](tree-window.md)

[Agent action traces and tool recurrence](agent-intent.md) · [Protocol](agent-intent-plan.md)

[Co-located build and request service](contention.md) · [Raw records](contention-1.json)

[Consecutive zlib revisions](history.md) · [Retirement protocol](history-plan.md)

[Observer reliability regression study](reliability.md)

[Waiting, memory and tail latency](idle.md) · [Initial plan](idle-plan.md) · [Jitter follow-up](idle-jitter-plan.md)

[Sixth study: process exit notification and launch overhead](exit-watch.md)

[Line markers and build reuse](key-audit.md) · [Two-window protocol](key-audit-plan.md)

[Fifth study: capability resolution and locked replay](delivery.md)

[Concurrent container recovery](burst.md) · [Shared budget plan](burst-plan.md) · [CPU crossover](burst-cross-plan.md)

[Fourth study: composable observation packages and matched pruning](composition.md)

[Matched range hints and reporting precision](range.md) · [Range protocol](range-plan.md) · [Tier protocol](range-tier-plan.md)

[Third study: observation windows and shared workers](windows.md)

[Container reclaim and prefetch](box.md) · [Primary protocol](box-plan.md) · [Staged protocol](box-staged-plan.md)

[Second study: CPU accounting across process boundaries](accounting.md)

[Training recovery, prefix replay and agent effects](../research/ai-state.md) · [Protocol](ai-state-plan.md)

**Question.** How much end-to-end time does a short fixed job spend in each launch configuration? This exploratory pilot cannot establish the value of phase information over OS counters.

Run from the repository root on an isolated Linux host with at least two allowed CPUs, Python 3.12 and permission to set your own child's affinity.

```sh
python3 -m benchmark.pilot --blocks 24 --seed 42 > replication.json
```

## Protocol

One untimed warm-up per arm, then 24 blocks with one run per arm in seeded random order. Each run launches a fresh process. Wall time uses the monotonic clock around subprocess invocation through return, including startup, IPC, log capture and exit. All arms import the same workload modules and perform three sets of 5,000 SHA-256 calls on 5,000 bytes with a 50 ms blocking sleep after set two. Names such as compile are synthetic labels.

| Arm | Behavior | Median elapsed (ms) |
|---|---|---:|
| direct | Workload alone, event reporting disabled | 139.87 |
| observe | Wrapper, phase messages, sampling, JSON output, no control writes | 191.55 |
| affinity | Same wrapper plus main-thread CPU placement | 192.25 |

[Raw result](pilot-1.json) · Linux 6.18.64, x86-64, Python 3.12.16, nine allowed logical CPUs. CPU quota, frequency, host contention and virtualization were uncontrolled. Each object in blocks_ns is one block in execution order, measured in nanoseconds. The result stores no command arguments or identifiers.

Subtract within each block, then take the median. Observe minus direct was **+51.51 ms**, affinity minus observe **−0.31 ms**, affinity minus direct **+51.61 ms**. Both wrapped arms were slower than direct in all 24 blocks. Affinity was faster than observation in 12. Medians of differences need not equal differences of medians.

[State boundaries](../research/state-boundaries.md) tests independent prefix lookups and correlated checkpoint failures with finite offline controls. See the [protocol](boundaries-plan.md) and [counts](boundaries-results.json).

## Limits

This compares whole programs. It cannot attribute 51.51 ms to a particular syscall, scheduler, sampling step or polling interval. A received event does not prove timely application. The pilot does not measure tail latency, energy, throughput or behavior of a real agent. An incomplete stream, failed process, mask mismatch or timeout aborts the run. Retain the failure report when replicating. Never discard failures to produce a clean series.

The script exercises the source CLI. The [packaged launcher](../deploy/README.md) is tested separately. See the [planned controls](../research/README.md) before interpreting this as a scheduling comparison.
