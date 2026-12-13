# Module selection in four observation packages

**Engineering note 03** · Original snapshot at `research/wp03-v1.0`. Broader design proposals remain unverified.

[Chinese note](composable-os.zh-CN.md) · [Experimental record](../benchmark/composition.md) · [Build guide](../deploy/README.md)

AxiomOS contributors. AI-assisted exploratory work on one Linux host. Independent replication and peer review are pending.

## What should remain stable?

A task can keep the same identity and acceptance test across platforms, yet require different execution boundaries. A process counter cannot satisfy a demand for whole-subtree CPU accounting. A component should declare scope, units, authority, validity and failure behavior. Hardware support and current permissions must be checked separately from package contents.

The proposed architecture separates platform enforcement, task semantics and selectable implementations. The agent supplies dependencies and acceptance criteria. Cluster scheduling assigns resources and placement. The node validates local capabilities and reports measured scope. Shared hardware needs a single physical accounting boundary. This design has not been validated across machines.

## What is implemented?

A Linux user-space experiment separates a cooperative lifecycle from two read-only collectors. Each collector can be omitted, optional or required at launch. Four sample packages share identical core bytes. The launcher probes the bootstrap process before releasing the requested command. Missing mandatory counters block execution. Later gaps are marked explicitly. Hard isolation or continuous enforcement would require stronger guarantees.

The architecture is compatible in principle with distribution packaging, containers, virtual machines and specialized execution modules. The experiment depends on Python and Linux. It supplies no kernel, device support, guest image or live component migration.

## What did the measurements rule out?

In 12 randomized blocks the event-only artifact was 15.54% smaller than the diagnostic artifact but faster in only seven blocks. In a second comparison we kept the event-only settings identical and varied only whether unused collector source files were included. The smaller artifact was faster in nine of 24 pairs with a median paired time difference of +1.303 ms. Neither experiment establishes a speed advantage or a slowdown. Prefer a single configurable artifact if independent packaging cannot justify its maintenance cost.

An important next test is a long-lived supervisor against the same direct command, with explicit recovery and per-task cleanup checks. Reproduce on Arm64 and x86-64 before proposing cross-platform support.
