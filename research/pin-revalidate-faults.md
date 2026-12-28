# Pin revalidation under composed faults

This R18 experiment evaluates H29 in the frozen deterministic SQLite model. It is an evidence experiment, not a fix or a production-safety claim. The matrix is exactly five paths × eight scenarios × three cuts: 120 cells. Each archived cell has the preregistered 44-field tuple. The paths include `pin_revalidate_u2_auth`, the barrier composition, auth-at-U without U2, visible pinning, and the unpinned auth-U2 control. The scenarios include the cooperative baseline plus X01, X03, X06, C01 and C02.

## Decision

All 120 observed tuples equal `EXPECTATIONS_JSON`, two independent replays are byte-identical, and the archive is complete. Therefore H29a, H29b, H29c and H29d are **SUPPORTED** within the frozen model. None is INDETERMINATE and no COUNTEREXAMPLE was observed. This result is deliberately limited to a deterministic, single-process, integer-step model backed by real SQLite tables and transactions.

H29a: the two composed paths retain the clean H1 result. Across S01/S04/S05 and all three cuts, each has `wrong_delivery_at_U=0`, `consumed_stale=0`, `effect_after_revocation=0`, `false_reject=0`, `post_u_wrong=0`, and no leak, rejected release, or cross-incarnation release. Each path records nine hold steps and nine release attempts. The barrier path's S05 after-U case reaches its frozen bounded timeout; this is fail-closed rather than evidence of successful delivery.

H29b: fault costs are visible rather than erased. For C01 crash-during-hold, each of the four pin paths totals three leaked refs and three unreleased-on-crash observations. Its after-V cell records one deferred write, two starvation steps and one unapplied write; after-U also records an unapplied write. The reader makes no release attempt after the modeled crash. The no-pin control has none of these pin costs. X03 gives each pin path three leaked refs and three rejected releases because the uncooperative rebind bypasses deferral. C02 models slot-only downgrade plus reuse. Each pin path records `cross_incarnation_release=[0,1,1]`: the weakened slot predicate can release a ref on the new incarnation. This is an ABA witness, not a claim about memory safety.

H29c: U2 and post-U boundaries remain. In X01 every path has three stale consumptions and three effects after revocation: revocation occurs after the U2 decision and before the effect. For X06, auth U2 blocks all three cells, while barrier and visible paths consume stale data in all three cells. The barrier composition has one after-U wrong result. Across the full table `post_u_wrong=7`. Pinning and a visibility barrier therefore do not eliminate uncooperative queue bypass or U2-to-effect TOCTOU.

H29d: the complete integer totals are: `wrong_delivery_at_U=8`, `consumed_stale=40`, `effect_after_revocation=32`, `false_reject=12`, `revalidation_blocked=27`, `refs_leak=24`, `release_rejected=12`, `cross_incarnation_release=8`, `deferred_writes=4`, `hold_steps=80`, `starvation_steps=8`, `u2_wait_steps=2`, `u2_timeout=1`, `barrier_timeout_total=3`, `post_u_wrong=7`, `unreleased_on_crash=12`, `unapplied_writes=8`, and `release_attempted=80`. Delivered payload is A in 98 cells and absent in 22.

## Attribution and compatibility

The inherited model was independently checked over all eight original paths, twelve original scenarios and three cuts. All 288 shared cells match R15 on the inherited first 39 fields. Thus the C01/C02 additions and the new `pin_auth_u` control did not alter the archived R15 semantics. In particular, `no_pin_u2_auth` has zero C01/C02 pin costs. The atomic-guard counterfactual for C02 has no matrix row and remains INDETERMINATE; no numeric result is inferred for it.

## Evidence and reproduction

The compact JSONL archive has 120 lines and 110905 bytes. SHA-256 is `fafc3c62a4c01214d5a0a6226013c2c87a55ae6c13be9f035d1c32edbc4ed6e2`. Rows are ordered by frozen path, scenario and cut, and object keys are deterministically sorted. Capture writes a temporary file, validates count and byte budget, fsyncs, and atomically publishes; injected short and failed runs leave no target or temporary artifact.

Reproduce from the repository root:

```sh
/usr/bin/python3 -m unittest -v test_pin_revalidate_faults
work=$(mktemp -d)
python3 -m benchmark.pin_revalidate_faults_capture "$work/rows"
cmp "$work/rows" benchmark/pin-revalidate-faults-results.jsonl
wc -l -c benchmark/pin-revalidate-faults-results.jsonl
shasum -a 256 benchmark/pin-revalidate-faults-results.jsonl
```

## Limits

C01 is only a modeled reader that stops before release. There is no real process crash, recovery, lease expiry, or scavenger, so leak probability and recovery time cannot be inferred. C02 directly applies a non-atomic slot-only downgrade and uncooperative reuse in SQL; it is not filesystem failure or WAL recovery. `K_BARRIER=2`, starvation and wait counters are logical steps, not latency or throughput. The experiment does not model threads, networks, multiple hosts, malicious-writer completeness, or real crash consistency, and it does not change any validity contract or release criterion.
