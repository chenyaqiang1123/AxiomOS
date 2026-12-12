# AxiomOS: From Resource-Centric to Task-Centric Operating Systems

**Working paper 01 · v0.1 · English research brief**
[Full paper in Chinese](task-centric-os.zh-CN.md) · [Protocol](../benchmark/accounting.md) · [Data](../benchmark/accounting-1.json)

AxiomOS contributors. AI-assisted draft and implementation. Single-host exploratory results, pending external review and replication.

## What should be a first-class object?

A build coordinator can be blocked while its children consume most of the CPU. A coordinator waiting for a remote model can look equally idle while the local machine has no work. A single wait label cannot distinguish these cases. The information we need is the scope of ongoing work and the dependency being awaited.

We propose treating an end-to-end task as the unit of accounting and evaluation first. Threads remain schedulable entities. A task has an identity, an evolving dependency graph, a deadline if applicable, an authorized budget and an acceptance test. Retries consume resources but can contribute at most one successful outcome for the original task.

The separation of protection and resource accounting has a long history, including [Resource Containers, OSDI 1999](https://www.usenix.org/conference/osdi-99/presentation/resource-containers-new-facility-resource-management-server-systems). The open question for agents is whether the runtime can provide timely, actionable information beyond existing system counters at an acceptable cost.

## A boundary test

We compared the same digest inside a Python coordinator and in a forked child. We also compiled and executed a small native C policy test. Across 24 randomized blocks, the median share of measured CPU time charged to waited-for children was 0%, 98.627% and 97.345%, respectively. The denominator is coordinator plus waited-for child CPU time in each measurement interval. This measures local accounting scope, not scheduler speedup, agent-wide cost or real-time observation quality.

An important failure mode survives correct accounting at exit. A child that executes in one window may only be reaped in the next. A predictor trained against the time its parent receives the charge could learn the wrong phase. Before testing short-window prediction we need to validate both the total and the timing of charges.

## A decision rule for engineering

1. Define the population of work, include failures and retries, avoid double counting nested groups and report unattributed CPU explicitly.
2. Compare live group accounting, final process counters and a controlled execution timeline. Separate dedicated process trees from shared workers.
3. Compare OS-only signals, genuine and shuffled phase labels, and dependency types with the same prediction budget.
4. Hold the actuator fixed. Evaluate on-time accepted tasks per submission under fixed budgets and neighbor latency constraints. Count all integration costs.
5. Keep the simplest mechanism that meets those constraints. A new kernel object needs a measured failure of existing mechanisms.

Please report counterexamples, especially shared worker pools, detached jobs or phase labels that arrive too late. See [contribution guidance](../CONTRIBUTING.md).
