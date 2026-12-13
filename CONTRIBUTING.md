# Replicate, challenge or improve AxiomOS

Read the [merge and release rules](GOVERNANCE.md). Branch from the intended target. Use a pull request and resolve all review threads. Never push directly to main or release branches. Include the tested revision and rollback instructions.

**First open question** — will the observation overhead recur on Arm64 and on longer jobs? A failed reproduction is useful. Please open a GitHub issue with the following fields, or propose a pull request with sanitized evidence.

- Exact commit, hypothesis, expected counterexample and any deviations from [pilot 1](benchmark/README.md)
- Architecture, Linux distribution and kernel, Python, CPU limits, isolation, background load and clock settings if known
- Workload revision, command, block count, seed, anonymized raw measurements and failures
- Paired differences, uncertainty, limitations and an explanation that could disprove your interpretation

For engineering changes, describe the affected scope, tests, failure behavior and rollback. Run `make check` as a regular Linux user. Keep kernel experiments separate. Include a regression test when possible. Follow [security guidance](SECURITY.md).

For research contributions, distinguish assumptions, observations and proposed actions. Record authorship and AI assistance for each publication separately. The initial research plan, documentation, observation package and pilot were prepared with AI assistance. The checked-in pilot records local program execution. Independent review is pending.
