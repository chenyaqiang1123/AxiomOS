# Accounting 1 · Where does the CPU time go?

[中文研究稿](../research/task-centric-os.zh-CN.md) · [English brief](../research/task-centric-os.md) · [Raw records](accounting-1.json) · [Runner](accounting.py)

## Replication

Use a single-threaded Python interpreter on Linux, a C11 compiler named cc and an executable temporary directory. No privileges or controller writes are needed. From the repository root run

```sh
python3 -m benchmark.accounting --blocks 24 --seed 42 > my-accounting.json
python3 -c 'import json; print(json.load(open("my-accounting.json"))["summary"])'
```

The driver performs one warm-up per arm, discarded from the record. Each block executes all three arms sequentially in a seeded random order, preserved in JSON key order. A failed digest, unsuccessful build or unexpected assertion output aborts the run. Report failures with failed command and sanitized diagnostics. The recorded input hashes identify the C sources.

| Arm | Work observed in one interval |
|---|---|
| inline | The Python coordinator hashes 50,000,000 bytes in 10,000 updates and verifies the digest. |
| forked | One forked child repeats that computation and verification. The coordinator waits and checks its exit status. |
| build_test | The coordinator invokes cc on kernel/test_policy.c and runs the resulting native executable. It checks the output for five passing assertions. This is a small real build. No BPF is built or loaded. |

The first two arms check sensitivity to work placement. The forked path includes fork, wait and exit costs. Do not compare the build's absolute cost to the hash arms as equivalent work.

## Estimator

For each interval, take differences of user plus system CPU time from [getrusage](https://man7.org/linux/man-pages/man2/getrusage.2.html) for RUSAGE_SELF (S) and RUSAGE_CHILDREN (C). S is the coordinator process including its threads. C covers terminated children that have been waited for, including deeper work propagated through waits. Report the median of 100 × C / (S + C) across blocks. The two counters are sampled consecutively, rounded to microseconds. Wall time in nanoseconds is separate. C and S are accounting quantities, not utilization percentages.

## Observations

Linux 6.18.64, x86-64, Python 3.12.16, GCC 14.2.0. One environment, 24 blocks, 72 measured intervals.

| Arm | Median S (µs) | Median C (µs) | Median child share | Observed min–max |
|---|---:|---:|---:|---:|
| inline | 31,591.5 | 0 | 0% | 0–0% |
| forked | 439.5 | 31,603 | 98.627% | 97.529–99.715% |
| build_test | 935.5 | 32,301 | 97.345% | 94.274–98.787% |

A process-only counter misses most of **these measured CPU charges** in the two synchronous child-heavy arms. The range is descriptive, not a confidence interval. The result is specific to the chosen boundaries. It excludes interpreter startup, the controller, any uncollected work, remote work and unrelated system services. It cannot establish how much of a real agent's total cost is missing.

## Interpretation and replication request

This harness measures completed work directly with getrusage. It does not use the runtime event stream or measure its accuracy. The runtime separately samples [proc stat fields 14–17](https://man7.org/linux/man-pages/man5/proc_pid_stat.5.html) at event boundaries with coarser clock ticks. A job can finish before another sample. A child's CPU charge may first appear after the phase that consumed it. A 100 ms prediction target cannot safely use that arrival time as execution time.

Please replicate on Arm64 and x86-64, report compiler versions and source hashes, and include any failures. A follow-up should compare live control-group accounting with the final counters in a delegated, isolated environment.
