# Child exit detection with pidfd and polling

**Engineering note 05** · Original snapshot at `research/wp05-v1.0`. Broader design proposals remain unverified.

[Chinese note](kernel-boundary.zh-CN.md) · [Reproduction](../benchmark/exit-watch.md) · [Raw observations](../benchmark/exit-watch-1.json)

AxiomOS contributors. AI-assisted exploratory work on one Linux host. Independent replication and peer review are pending.

## Minimize what?

Resident kernel code, the trusted computing base and the operations on a hot path are different quantities. Removing a driver from kernel space can move responsibility for device recovery to a service. Hardware offload can shorten a data path while leaving mapping, isolation and revocation obligations intact. A fixed-purpose single-tenant device can accept a whole-machine restart where a shared host must recover one tenant independently.

Our proposed method starts with a failure. If a tenant or its runtime disappears, which guarantees must still hold, who can enforce them and how soon? Keep enforceable mechanisms under independent authority. Give the component with the right information responsibility for task policy, retry and acceptance. This is a design test, not a proof of a universally minimal kernel.

## A small boundary with measurable consequences

A Linux pipe reaches end of file after all writers close. A [pidfd](https://man7.org/linux/man-pages/man2/pidfd_open.2.html) can signal the exit of a particular process. A dedicated [cgroup](https://docs.kernel.org/admin-guide/cgroup-v2.html) can separately indicate whether its subtree has live processes. None of those observations establishes business acceptance or completion of remote work.

In 32 paired blocks, with an extra writer deliberately retained, median time from a child marker immediately before exit to the parent's completed wait fell from 37.9201 to 0.2511 ms. The previous loop had a 50 ms check interval and the test child slept about 12 ms. With the final writer closed normally, the corresponding medians were 0.2526 and 0.2550 ms. The test includes exit and parent scheduling costs. It does not isolate kernel notification latency.

A separate launch comparison found median paired entry overhead of 11.2903 ms for the pidfd supervisor over direct execution. The gate still starts another interpreter. Exit notification does not remove this cost.

## Implications

The current user-space implementation selects pidfd when available, retains a periodic fallback and reports the direct command's status. Its event channel remains best effort. A process exit can precede descendant cleanup and application acceptance. The next controlled study should compare those three times and count premature completion under cancellation and worker failure.

Prioritize existing Linux mechanisms. Consider kernel extensions when an essential constraint remains unexpressible or an identified path dominates the service objective under matched conditions. No BPF scheduler, hardware offload, dedicated kernel, multi-tenant deployment or Arm64 verification was exercised in this study.
