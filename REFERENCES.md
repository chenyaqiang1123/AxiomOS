# Reading guide

- [ghOSt, Fast and Flexible User-Space Delegation of Linux Scheduling](https://research.google/pubs/ghost-fast-and-flexible-user-space-delegation-of-linux-scheduling/) motivates separating policy from mechanism. Our question is the incremental value of a phase signal given a fixed actuator.
- [Caladan, Mitigating Interference at Microsecond Timescales](https://www.usenix.org/system/files/osdi20-fried.pdf) motivates measuring interference and neighbor latency. A single-process pilot cannot answer that question.
- [Linux thread affinity](https://man7.org/linux/man-pages/man2/sched_setaffinity.2.html) defines the scope of a CPU mask.
- [Linux cgroup v2](https://docs.kernel.org/admin-guide/cgroup-v2.html) describes delegation and CPU controls. Verify the target hierarchy before designing a test.
- [Linux extensible scheduler class](https://docs.kernel.org/scheduler/sched-ext.html) describes sched_ext and its evolving interfaces. Match the target kernel before compiling.

This is a starting bibliography. The cited work does not validate AxiomOS.
