# AxiomOS v0.3.0

AxiomOS explores how Linux can adapt CPU allocation as an AI agent moves between planning, compiling, testing and waiting. The Python runtime listens for phase changes and adjusts CPU affinity. The experimental BPF scheduler is separate and has not been loaded or verified in the kernel.

## Quick start on Linux

Use Python 3, Make and a C11 compiler. Run the demo with trusted workloads only.

```sh
python3 runtime.py -- python3 demo_runtime.py
python3 -m unittest -v
make -C kernel test
```

## License

[MIT](LICENSE) applies to all files except [kernel/axiom.bpf.c](kernel/axiom.bpf.c), which retains [GPL-2.0](kernel/COPYING).

## v0.1.0 lifecycle prototype
Userspace prototype, not a bootable OS. Python 3 on Linux. Previous CLI retained in axiomos.py.

`python lifecycle.py --mock --interval .1 -- sleep 1` runs a real child with simulated resource writes. JSONL output is the audit stream. Phase events are currently driven by a timer, not an external Agent Runtime. Task.event is the in-process event API; there is no network API yet.

`python lifecycle.py --cgroup-parent /path/to/delegated/cgroup -- sleep 2` uses real cgroup v2 CPU controls. Requires a writable delegated parent with cpu controller enabled for children. Do not run against an arbitrary system cgroup. The workload must not leave descendants running; cleanup otherwise fails visibly. Two control writes are not atomic; rollback is best effort. CPU weight is relative; quota is a cap, not a reservation. Current environment has read-only cgroup mount; real backend not integration-tested. Policies are illustrative, not tuned. No SchedCP/eBPFOS/sched_ext integration yet. Backend contract: attach(pid), apply(Policy) returning observed settings, close(). Future adapters require separate validation. No AI-generated privileged code is executed.

`python -m unittest -v` runs tests. TEST_RESULTS.txt and DEMO.jsonl record current execution.

## v0.2.0: cooperative runtime events
Run `python3 runtime.py -- python3 demo_runtime.py` and `python3 -m unittest -v`.
Applications import `runtime.notify` to report plan/compile/test/wait over an inherited private pipe. The affinity backend changes only the managed main thread's allowed CPUs, restoring the original mask outside wait. This is not CPU reservation or a custom scheduler. Events are cooperative, not authenticated against descendants; no acknowledgement or delivery guarantee at process exit. Telemetry samples cumulative process CPU time and RSS at events; no final sample after exit. cgroup backend remains unverified on a writable delegated hierarchy. `python3 sched_probe.py` probes sched_ext visibility only; no sched_ext loader or algorithm is implemented. SchedCP/eBPFOS integration and comparative performance benchmarks remain future work. Not a bootable OS. Use trusted workloads only; no process-tree containment guarantee.

## v0.3.0 experimental kernel execution plane
See kernel/README.md. Added shared C slice policy, experimental sched_ext BPF enqueue source, and phase-map encoding. The existing runtime remains unchanged and does not write the BPF map. No BPF loader, kernel image, SchedCP or eBPFOS integration has been completed. Run `make -C kernel test` and `python3 -m unittest -v` for host tests.
