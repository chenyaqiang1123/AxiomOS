# AxiomOS

[Governance](GOVERNANCE.md) · [Changelog](CHANGELOG.md) · [Releases](https://github.com/chenyaqiang1123/AxiomOS/releases) · [v0.4 scope](releases/0.4-plan.md)

**Can Linux make better resource decisions when an AI agent reports its current phase?**

[简体中文](README.zh-CN.md) · [Research](research/README.md) · [Reproduce the pilot](benchmark/README.md) · [Deployment lab](deploy/README.md) · [Roadmap](ROADMAP.md) · [Citation](CITATION.cff)

AxiomOS is an open systems research project and a Linux prototype. The agent chooses the work. A local controller receives a small phase label such as `compile` or `wait` and can sample the process or change a CPU control. We want to learn when this extra information is worth collecting.

**Development after v0.3.0 · lab use only.** There is no bootable distribution or production scheduler. The [experimental kernel code](kernel/README.md) is separate from the running user-space path.

## Build state after a revision switch

In a [native compilation pilot](benchmark/build-state.md), retaining old objects helped on a quick return and hurt on a lasting switch. The two traces shared their first eight requests. All 3,456 test requests passed object and execution checks. No runtime cache is enabled.

## When does earlier weighting help?

A [two-host contention experiment](benchmark/onset.md) advanced the same weight change by 50 ms. Under high contention the task finished about 14 ms sooner while service p99 rose by 2.6–2.8 ms. One host missed the predeclared uncertainty bound. The early arm also behaves like a fixed high weight, so these data alone cannot justify adding hints.

## Predicting demand and controlling CPU weights

In a [paired build and service experiment](benchmark/weights.md), a scripted hint reduced 100 ms forecast error on one x86-64 and one Arm64 host. Earlier weight changes failed the predeclared criteria. Both deadlines and service limits were met in 2/12 versus 4/12 blocks on x86-64 and 9/12 versus 11/12 on Arm64 (hints versus system signals). Runtime defaults are unchanged.

## Equal-budget placement pilot

In a [single-host zlib build pilot](benchmark/equal-budget.md), hints led to the same compiler placement as static isolation. All eight paired runs were slower than the OS signal policy. Service p99 improved in only four pairs. This pilot does not evaluate cgroup weight control.

## Supervision cost and task-tree CPU

[Paired launch measurements](benchmark/launch-cost.md) · [Delegated Linux runs](benchmark/tree-window.md) · [Source integration](deploy/README.md)

An existing Python caller can reuse the observer and select an optional C launch gate. In 12 paired five-build trials on one x86-64 host this saved a median 62.52 ms over a fresh observer CLI. Group CPU advanced before worker reaping on both Linux CI architectures. Resource-control benefits remain unproven.

## Local work during a wait

[Contention pilot](benchmark/contention.md) · [Raw samples](benchmark/contention-1.json) · [Optional hints and research design](research/hints.md)

A compiler can keep working while its parent waits. The observer now records optional dependency and compute hints. Only the separate experiments use them for control. A paired local build and request-service trial found measurable interference and extra launch cost. Scheduling benefit remains open.

## Observer reliability

[Regression study](benchmark/reliability.md) · [Event format and limitations](deploy/README.md) · [Historical snapshots](docs/snapshots/README.md)

The observer rejects oversized records, drains queued events after exit and reports direct-child usage separately. Use a new event log to preserve the workload's stdout and stderr.

```sh
python3 runtime.py --backend observe --event-log run.jsonl -- python3 demo_runtime.py
```

The log path must not exist. Successful child exit does not certify complete event delivery or descendant cleanup.

## Engineering note 05

[Child exit detection with pidfd and polling](research/kernel-boundary.md) · [中文全文](research/kernel-boundary.zh-CN.md) · [Exit and launch study](benchmark/exit-watch.md)

The supervisor now watches the direct child via pidfd when available. A held pipe writer can delay the older periodic exit check. Normal pipe closure showed little difference. The direct command's exit is only one part of task completion.

## Engineering note 04

[Link modes, size limits and replay for one C task](research/capability-delivery.md) · [中文全文](research/capability-delivery.zh-CN.md) · [Record and replay](benchmark/delivery.md)

One C11 task, two link modes and an explicit artifact limit. Passing the same acceptance test and reproducing a particular binary are different requirements.

## Engineering note 03

[Module selection in four observation packages](research/composable-os.md) · [中文全文](research/composable-os.zh-CN.md) · [Build profiles](deploy/README.md) · [Measurements](benchmark/composition.md)

Build one observation launcher with different collectors and failure policies. Smaller artifacts did not show a consistent launch-time advantage.

## Research paper 02

[Execution state and resource attribution](research/execution-state.md) · [中文全文](research/execution-state.zh-CN.md) · [Experiment and offline tool](benchmark/windows.md)

How soon can we observe work, and which task should receive the charge? We compare three Linux CPU counters and show why equal request counts can conceal unequal work.

## Research paper 01

[From Resource-Centric to Task-Centric Operating Systems](research/task-centric-os.md) · [中文全文](research/task-centric-os.zh-CN.md) · [Reproduce the accounting study](benchmark/accounting.md)

In a small C build and test, waited-for children accounted for a median 97.345% of measured coordinator-plus-child CPU time. This is a measurement boundary issue. It does not imply a speedup.

## First result

In [24 randomized blocks](benchmark/pilot-1.json) of a short synthetic workload, the observation wrapper added a median paired **51.51 ms** over direct execution. Changing CPU affinity beat observation alone in **12 of 24** blocks. We found no consistent advantage here. Test longer lived jobs and isolate launch cost before proposing a rollout.

## Try it on Linux

Use an ordinary account, Python 3.12 (tested), Make and a C11 compiler. Only run trusted commands. The packaged entry point accepts observation only. The legacy source CLI still defaults to affinity. Omitting `--backend` prints a notice to stderr; use `--backend observe` for telemetry only.

```sh
python3 deploy/build.py observe.pyz
python3 -I observe.pyz -- python3 demo_runtime.py
make check
python3 -m benchmark.pilot --blocks 24 --seed 42 > replication.json
```

The build refuses to overwrite an existing file. The pilot deliberately changes the test child's CPU affinity. Read [lab requirements and rollback](deploy/README.md) before integration.

## What runs today

| Path | Effect | Boundary |
|---|---|---|
| observe | Reports phases, CPU time and resident memory | Cooperative events can be lost on exit |
| affinity | Narrows the main thread to one allowed CPU during wait | Other phases restore the initial mask |
| cgroup v2 | Experimental CPU weight and quota writes | Writable delegation and cleanup still need testing |
| sched_ext | C policy tests and BPF source | No loader or runtime map integration |

[Historical CLI notes](docs/history.md) · [Contributions and replication](CONTRIBUTING.md) · [Security limits](SECURITY.md) · [Research background](REFERENCES.md)

Code and documentation use [MIT](LICENSE) except [kernel/axiom.bpf.c](kernel/axiom.bpf.c), which retains [GPL-2.0](kernel/COPYING). Cite the exact commit. This project has no assigned DOI or peer-reviewed results in this snapshot.
