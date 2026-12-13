# AxiomOS changelog

## Unreleased · v0.4 development

- Added bounded frame handling, exit accounting and separate event logs. Known limits include blocked sinks, descendant cleanup and signal forwarding.
- Added optional compute hints, an embedded observer and an optional C gate. No policy authority is granted by hints.
- Added Linux x86-64 and Arm64 checks, tests in a delegated control group and [reproducible studies](benchmark/README.md).
- Added [version governance](GOVERNANCE.md) and a publication manifest. The five research snapshots have a separate version sequence.

## v0.3.0 · Retrospective baseline

[Source commit](https://github.com/chenyaqiang1123/AxiomOS/tree/a48da39bd3580507e2a03f333217a91947d823ef) · [Scope and known issues](releases/v0.3.0.md)

The original public Linux prototype introduced cooperative phase reporting, experimental resource controls, C policy tests and an unverified BPF sketch.
