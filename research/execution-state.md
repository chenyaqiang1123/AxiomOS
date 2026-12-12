# AxiomOS: Execution state and resource attribution for agent tasks

**Working paper 02 · v0.1 · English brief**

[Chinese paper](execution-state.zh-CN.md) · [Protocol](../benchmark/windows.md) · [Data](../benchmark/windows-1.json)

AxiomOS contributors. AI-assisted exploratory work on one Linux host. Independent replication and peer review are pending.

## What is identifiable?

A coordinator can wait while a child runs. One thread can serve two tasks in alternating intervals. These two cases require separate evidence for logical identity, execution state and resource ownership. A task may have multiple attempts. Each attempt can contain concurrent activities. A binding connects an activity to an execution entity for a limited period. Trace identifiers alone do not authorize control.

Our prototype reconciles exclusive intervals from one thread CPU clock. The sum of all task charges plus unassigned CPU equals the window delta. Repeated identical event IDs count once in that window. Conflicting replay, overlapping intervals and mismatched worker IDs are rejected. Conservation cannot establish that the caller supplied honest labels.

## Two counterexamples

In 96 synchronized intervals with one single-threaded child, the parent's waited-child CPU charge never changed before reaping. Mean absolute discrepancies against the child's process CPU clock were 20.0600 ms for the parent's waited-child delta, 3.4766 ms for the child's stat delta and 0.0227 ms for its leader schedstat delta. These counters can share underlying accounting mechanisms. We measured agreement at cooperative boundaries, not independent clock accuracy.

One worker then served two synthetic tasks equally often but with deliberately unequal CPU demands. The heavier task consumed a median 89.991% of labelled CPU. Equal division missed by 39.991 percentage points. Swapping the demands preserves aggregate count and roughly preserves CPU total while reversing the correct assignment. Without additional information the split is underdetermined.

## Deployment implications

Measure the thread, process or dedicated group that actually executes the work. Keep unknown charges explicit. Report allocation rules for shared accelerator batches and shared KV blocks separately from physical totals. Only the single-thread CPU case is implemented here. Next compare short-lived thread churn with dedicated cgroup v2 accounting and quantify instrumentation cost before evaluating phase prediction.
