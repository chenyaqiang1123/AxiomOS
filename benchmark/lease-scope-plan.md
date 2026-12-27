# Lease-scope preregistration

## Question and frozen contract

This deterministic experiment asks when validate-then-use preserves **current
validity** after authorization lifetime is separated from object identity.  At
U, G1 is valid exactly when slot 1 is `('A',1,7)`, an unrevoked, unexpired
object-bound grant for `(1,7)` exists, and its lease is strictly later than the
logical clock.  Payload equality alone is not validity.

The SQLite model uses WAL and three connections: reader, writer, and a
`query_only` witness.  `slots(slot,payload,instance,generation,location,refs)`
and `grants(grant_id,subject,target_instance,target_generation,target_slot,
lease_until,revoked,revoked_visible,binding)` are independent tables.
Revocations enter `revoke_queue(grant_id,due_step)`; a barrier makes every
authoritative revocation visible before U.  Time is integer schedule steps;
there is no randomness, wall clock, thread, or retry.

## Frozen matrix

Paths are `once`, `recheck`, `snapshot`, `pin`, `use_atomic`, and
`use_atomic_barrier`.  Cuts are `before_v`, `after_v`, `after_r`, and
`after_u`.  Fifteen scenarios yield exactly 6 x 15 x 4 = 360 rows.

| id | scope | identity event | grant event | delta | cooperation |
|---|---|---|---|---:|---|
| S01 | baseline | none | valid | 0 | cooperative |
| S02 | baseline | move | valid | 0 | cooperative |
| S03 | in-scope | recreate | valid | 0 | cooperative |
| S04 | in-scope | rebind | valid | 0 | cooperative |
| S05 | in-scope | delete | valid | 0 | cooperative |
| S06 | in-scope | none | expired | 0 | cooperative |
| S07 | in-scope | none | revoked | 0 | cooperative |
| S08 | in-scope | none | revoked | 1 | cooperative |
| S09 | in-scope | none | revoked | 2 | cooperative |
| S10 | in-scope | recreate | expired | 0 | cooperative |
| S11 | in-scope | none | revoked | 0 | cooperative |
| S12 | in-scope | move | reissued | 0 | cooperative |
| X01 | out-of-scope | reuse generation 7 | valid | 0 | cooperative |
| X02 | out-of-scope | rebind | slot-only valid | 0 | cooperative |
| X03 | out-of-scope | rebind | valid | 0 | uncooperative |

`once` validates at V; `recheck` also validates at R; `snapshot` reads U from
the V snapshot; `pin` increments refs with a compound guard and only delays
cooperative identity writes; `use_atomic` binds both domains in one U query
using consumer-visible revocation; `use_atomic_barrier` first drains the
revocation queue and then performs that query.

## Hypotheses and decision rule

H1 is supported only if every in-scope barrier-atomic row has zero `wrong` and
zero `rejected_valid`.  H2 additionally requires authorization-only failures
for every pre-use path, a delayed-revocation failure without the barrier, and
failures for X01/X02/X03.  Any opposite observation is a counterexample.
WAL failure, a non-360/duplicate matrix, oracle drift, leaked refs, undrained
writes/revocations, exception, output above 1 MiB, or a run beyond 60 seconds
makes the result uncertain; no failed fragments are combined or rerun into the
main sample.

Each sorted compact JSON line contains the frozen identity/grant observation,
authoritative validity, delivery, and the preregistered decomposition:
`wrong`, `rejected_valid`, `missing`, `revoked_delivery`, `expired_delivery`,
`identity_mismatch_delivery`, `payload_match`, deferred writes, lag, guard
selects, and ref leakage.  The archive order is path, scenario, cut.

Linux verification may impose `ulimit -v 524288` and `timeout 60s`; the capture
itself enforces 360 rows and 1 MiB.  Do not use `ulimit -f` with SQLite WAL.
