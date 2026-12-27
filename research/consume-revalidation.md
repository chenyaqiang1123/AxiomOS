# Consume-point revalidation

## Result

The preregistered 60-case deterministic SQLite WAL experiment supports H1 and
H2. An authoritative recheck at U2 eliminated all H1 stale effects without an
H1 false reject. It did not eliminate the U2-to-effect TOCTOU boundary: X01 is
its sole stale effect across H1+H2.

The archive is 55,197 bytes and 60 JSONL rows. SHA-256:
`1103e883e0bf7c6008cf58866f597cb49b9da7f9616cc12598a634ae7a174e89`.

## Layer totals

Each cell is `consumed_stale / effect_after_revocation / false_reject /
revalidation_blocked`; the final two columns are wait and blocked steps.

| Layer | Path | Main counts | Wait | Blocked |
|---|---|---:|---:|---:|
| H1 | blind consume | 4 / 3 / 0 / 0 | 0 | 0 |
| H1 | authoritative-U blind consume | 3 / 2 / 0 / 0 | 0 | 0 |
| H1 | visible U2 recheck | 1 / 1 / 0 / 3 | 0 | 0 |
| H1 | authoritative U2 recheck | 0 / 0 / 0 / 4 | 0 | 0 |
| H1 | barrier U2 recheck | 0 / 0 / 0 / 4 | 1 | 1 |
| H2 | blind consume | 3 / 2 / 0 / 0 | 0 | 0 |
| H2 | authoritative-U blind consume | 3 / 2 / 0 / 0 | 0 | 0 |
| H2 | visible U2 recheck | 2 / 2 / 1 / 1 | 0 | 0 |
| H2 | authoritative U2 recheck | 1 / 1 / 1 / 2 | 0 | 0 |
| H2 | barrier U2 recheck | 2 / 2 / 2 / 1 | 2 | 3 |

H1 has U witness valid/invalid counts 4/2 per path and U2 valid/invalid counts
1/5. The visible recheck's one failure is S05, where delta 3 is not visible at
U2. The authoritative and bounded cooperative barrier paths meet the frozen H1
zero-stale, zero-false-reject criterion. Blind consumption reproduces 4/5
stale deliveries; authoritative U alone improves that only to 3/4.

H2 reproduces all six boundaries and costs. X01 revokes after U2 and before the
effect, so all five paths execute stale effects after revocation. X02 revokes
after the effect and is correctly irrelevant. Rechecks reject X03's changed
identity. X04 makes all three rechecks fail closed and falsely reject a valid
consume. X05 makes only the global barrier wait two steps, time out, and falsely
reject because an unrelated grant remains queued. X06 bypasses the queue:
visible and barrier rechecks miss it, while the authoritative recheck blocks it.

Across both layers the path totals for `consumed_stale / effect_after_revocation
/ false_reject / revalidation_blocked` are:

| Path | Totals |
|---|---:|
| blind consume | 7 / 5 / 0 / 0 |
| authoritative-U blind consume | 6 / 4 / 0 / 0 |
| visible U2 recheck | 3 / 3 / 1 / 4 |
| authoritative U2 recheck | 1 / 1 / 1 / 6 |
| barrier U2 recheck | 2 / 2 / 2 / 5 |

Thus H1 is **SUPPORTED** and H2 is **SUPPORTED** under the frozen model. There
were no counterexamples, uncertain outcomes, or deviations from the frozen
row oracle. The design text's aggregate caption says “each path 60 rows”; this
is only a wording error because its frozen matrix is explicitly 5 paths × 12
scenarios = 60 total, with 12 rows per path. The implementation uses that
unambiguous matrix and scenario→path order.

## Disclosures and deviations

- `queue_bypass`, `revocation_never_visible`, `revocation_lag_steps`, and
  `other_queue_converged` are scenario-label/parameter-derived diagnostics, not
  direct database measurements. The three-state verdict does not depend on
  them. The post-case drain loop separately verifies that cooperative queued
  work eventually converges.
- `identity_mismatch_effect` and `expired_effect` distinguish only identity and
  expiry causes; they are not an exhaustive decomposition of `consumed_stale`.
  The archive has 15 revocation-caused rows with `consumed_stale=1`, both cause
  flags zero, and `effect_after_revocation=1`.
- The design prose says `t_e=2`, while the frozen scenario table and
  implementation use `t_e=1`. The implementation follows the frozen table's
  causal ordering.
- The frozen plan's stopping-condition list does not explicitly name
  “barrier timeout still delivers” or “protocol not committed first.” The
  implementation asserts the former behavior, and the Leader protocol was
  committed before execution. The frozen plan is unchanged.
- Authoritative-read paths also call `drain`. This is harmless in the current
  matrix: no queued item has `due_step <= 1`, authoritative validity reads
  `revoked` rather than the visible bit, and the resulting 60 rows have zero
  differences. This disclosure does not reinterpret the archived fields as a
  DB-measured comparison.

## Reproduction

```sh
work=$(mktemp -d)
python3 -m benchmark.consume_revalidation_capture "$work/rows"
cmp "$work/rows" benchmark/consume-revalidation-results.jsonl
/usr/bin/python3 -m unittest -v test_consume_revalidation
/usr/bin/python3 -m unittest -v test_check_use test_lease_scope \
  test_pin_scope test_revocation_barrier test_validity_audit
```

The first suite independently hard-codes the 12×5 schedule oracle, asserts all
frozen numeric fields per row, checks schema/timing/accounting relationships,
reproduces archive bytes, and verifies that short, oversized, overlong, or
pre-existing captures never publish a partial artifact.

## Boundaries not verified

This is a single-process integer-step model. It does not verify real threads or
processes, crash recovery, networks or replicas, clock behavior, cross-domain
transactions, multi-object effects, authentication, starvation probability,
wall-clock latency, throughput, SLA behavior, production safety, exactly-once
execution, or any vendor cache/service behavior. The effect table is only
model bookkeeping. Authoritative revalidation assumes authoritative state is
readable in the same transaction domain. A bounded barrier cannot guarantee
completion for unbounded propagation, and revalidation narrows rather than
eliminates the decision-to-effect TOCTOU window.
