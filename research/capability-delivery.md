# Link modes, size limits and replay for one C task

**Engineering note 04** · Original snapshot at `research/wp04-v1.0`. Broader design proposals remain unverified.

[Chinese note](capability-delivery.zh-CN.md) · [Replication](../benchmark/delivery.md) · [Task contract](../deploy/contracts/policy.json) · [Data](../benchmark/delivery-1.json)

AxiomOS contributors. AI-assisted exploratory work on one host. Independent replication and peer review are pending.

## What does a task need to know?

An application can specify a hosted C11 environment, a native executable, an artifact size ceiling and an acceptance test. A distribution maintains the available implementations. A local resolver checks which allowed implementation can produce an admissible artifact. This separates requested behavior, concrete binding and observed outcome.

[RPM](https://rpm.org/docs/latest/manual/dependencies.html) already supports abstract dependencies, [Debian](https://www.debian.org/doc/debian-policy/ch-relationships.html) has virtual packages, and [Bazel](https://bazel.build/extending/toolchains) resolves toolchains against execution and target platforms. The research question is whether additional checks at task time prevent enough incorrect launches to justify their cost.

## One contract, two bindings

On one Debian x86-64 machine we used the same compiler and sources with dynamic and static linking. Both passed five native policy assertions. The artifacts were 16,096 and 793,664 bytes respectively. With a 64 KiB single-file ceiling only the dynamic executable qualified. Its shared libraries are outside the accounting boundary. This result cannot rank deployment footprints.

Across 16 randomized blocks per binding, each containing a direct build, fresh resolution and locked replay, all 96 measured binaries matched their respective within-mode digests. The digests differed between modes. A shared acceptance test and byte-identical replay answer different questions.

Fresh resolution added median paired costs of 50.521 ms for dynamic and 67.529 ms for static linking. Replay still probes and recompiles. A lock constrains selection but does not make this path cheap. The experimental record omits transitive toolchain inputs, dynamic runtime state and signatures. It cannot certify a hermetic or portable build.

## Decision criterion

Compare existing package and build tooling against live validation and evidence reuse. Count incorrect admissions and rejections under changed libraries, permissions and toolchains. Include validation cost in the deadline metric. Retain a task-time check only when it provides measurable value over simpler deployment controls. No cross-distribution, Arm64, container or cluster deployment has been validated here.
