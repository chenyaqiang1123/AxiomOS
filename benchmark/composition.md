# Composition 1 · package contents, launch behavior and cost

[中文论文](../research/composable-os.zh-CN.md) · [English brief](../research/composable-os.md) · [Main record](composition-1.json) · [Matched comparison](pruning-1.json)

## Reproduction

Use an ordinary account with Linux, Python 3.12, readable child stat and schedstat counters, Make and a C11 compiler for the full test suite. Run in a fresh checkout.

```sh
make check
python3 -m benchmark.composition > local-composition.json
python3 -m benchmark.pruning > local-pruning.json
```

Original environment for both runs: x86-64, Linux 6.18.64, Python 3.12.16. No root, control writes or external service are needed for the two benchmark scripts. Full tests also exercise experimental affinity on a test child. The runs use fresh processes, uncontrolled host load, a fixed seed of 42 and one discarded warm-up per arm. Preserve failures and raw records. Missing required counters or unexpected output abort the experiment.

## Package and failure checks

Each of the four example profiles was built twice, comparing SHA-256 digests. The raw record contains the file inventory, sizes, artifact digests and shared core digest. Sizes are uncompressed zipapp bytes, excluding Python, OS and workload. Run the recorded revision to reproduce artifact hashes. Later source edits can change them.

The test suite builds all nine combinations of two independent collectors and three settings per collector. It inspects actual package contents and embedded descriptors. For each selection, four simulated availability states exercise the sampler in process. A separate gated command verifies that simulated required failure prevents a marker file from being written while optional failure permits execution. This is fault injection, not a kernel failure test.

## Five-arm comparison

Each of 12 blocks includes a direct command and the four separately built artifacts, in randomized order. The same command sleeps 50 ms and hashes 500,000 bytes. Wrapped commands also send one cooperative event. The driver checks the digest, exit status, phase stream, telemetry keys and empty control result. Monotonic elapsed time covers process creation through exit and output capture. The driver runs from a temporary directory outside the source tree. Each object in blocks_ns preserves execution order.

| Arm | Bytes | Median ms | Median paired delta vs direct, ms |
|---|---:|---:|---:|
| direct | — | 63.632 | — |
| events | 7508 | 98.278 | +34.963 |
| process | 8392 | 102.220 | +37.825 |
| diagnostic | 8889 | 98.872 | +35.904 |
| portable | 8889 | 100.229 | +35.664 |

Subtract within each block before taking the median. Events beat diagnostic in 7/12 blocks. This comparison changes both package contents and enabled behavior. It cannot isolate sampling overhead or the effect of packaging alone.

## Matched follow-up

[Pruning driver](pruning.py) creates two copies with identical event-only configuration. It appends both inactive collector modules to one copy solely for the experiment. Neither loads a collector. Over 24 new randomized pairs the 7508-byte copy was faster in 9/24 pairs than the 8870-byte copy. Median trimmed minus retained time was +1.303 ms. The retained example simulates disabled modules in a fixed package. It does not implement a mutable runtime switch.

These small exploratory runs establish working artifact selection and observable launch costs. They do not establish a stable ordering of latency, service throughput, memory use or security of deployments.
