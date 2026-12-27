# Revocation-barrier preregistration

## Question and frozen contract

This experiment asks whether completing a cooperative revocation barrier, or reading
authoritative revocation state in the delivery transaction, removes deliveries made
during propagation lag.  It does not measure wall-clock latency, concurrency,
crash recovery, throughput, or a distributed replica.

The deterministic model uses SQLite WAL and separate `reader`, `writer`, and
`witness` connections; the witness is `query_only`.  `slots` identifies an object
by `(instance,generation,slot)`.  `grants` contains authoritative `revoked` and
consumer-visible `revoked_visible`, plus `rev_epoch` and `visible_epoch`.
Cooperative delayed revocations enter `revoke_queue(grant_id,due_step)`.
`drain(step)` changes only entries whose `due_step <= step`, setting
`revoked_visible=1, visible_epoch=rev_epoch` and deleting those queue entries.
An uncooperative writer does not enqueue its delayed revocation.

At the actual U step, the independent witness defines validity as slot 1 being
`('A',1,7)` and an unrevoked, unexpired, object-bound S1 grant targeting `(1,7,1)`.
Wrong means that a value was delivered when this predicate is false, or the value
is not `A`; rejected-valid means that the predicate is true but no value is
delivered.  Witness truth never uses the visible revocation mirror.

All delivery paths use one joined slots/grants query.  Its identity join accepts a
slot-only grant or an exact target identity, and its fixed S1 guard accepts a
slot-only grant or `(instance,generation)=(1,7)`.  It requires `lease_until > t_U`.
The only varying predicate is:

| path | barrier | predicate | timeout |
|---|---|---|---|
| `use_atomic` | none | `revoked_visible=0` | n/a |
| `barrier_partial` | `drain(t_U_pre)` | `revoked_visible=0` | n/a |
| `barrier_full` | wait at most K steps for an empty queue | `revoked_visible=0` | reject |
| `barrier_full_open` | same | `revoked_visible=0` | continue |
| `auth_read` | none | `revoked=0` | n/a |
| `auth_epoch` | none | `revoked_visible=0 AND rev_epoch=visible_epoch` | n/a |

Full barriers drain steps `t_U_pre+1` through `t_U_pre+K`, stopping when the queue
is empty.  Thus `t_U=t_U_pre+barrier_wait_steps`.  Timeout is recorded if the queue
remains nonempty.  A closed timeout delivers nothing and records one barrier
rejection; an open timeout executes the read.  No event is injected while waiting.
`blocked_steps=barrier_wait_steps+rejected_by_barrier`.

## Matrix and event discipline

The order is six paths, then 17 scenarios, then cuts `before_v`, `after_v`,
`after_r`, `after_u`: 408 rows.  The first three cuts apply their event at logical
step 1 before U and have `t_U_pre=1`; `after_u` reads at step 0 and applies its event
at step 1 afterward.  V and R retain schedule positions but do no extra read.

| id | layer | identity | grant | delta | K | writer |
|---|---|---|---|---:|---:|---|
| S01 | H1 | none | valid | 0 | 4 | cooperative |
| S02 | H1 | recreate | valid | 0 | 4 | cooperative |
| S03 | H1 | rebind | valid | 0 | 4 | cooperative |
| S04 | H1 | delete | valid | 0 | 4 | cooperative |
| S05 | H1 | none | expired | 0 | 4 | cooperative |
| S06 | H1 | none | revoked | 0 | 4 | cooperative |
| S07 | H1 | none | reissued | 0 | 4 | cooperative |
| S08 | H1 | none | revoked | 1 | 4 | cooperative |
| S09 | H1 | none | revoked | 2 | 4 | cooperative |
| S10 | H1 | move | revoked | 3 | 4 | cooperative |
| S11 | H2 | none | revoked | 3 | 2 | cooperative |
| X01 | H2 | none | future_revoke | 1 | 4 | cooperative |
| X02 | H2 | none | post_u_revoke | 0 | 4 | cooperative |
| X03 | H2 | none | revoked | 1 | 4 | uncooperative |
| X04 | H2 | none | other_revoke | 3 | 2 | cooperative |
| X05 | H2 | rebind | slot_only | 0 | 4 | cooperative |
| X06 | H2 | reuse | valid | 0 | 4 | cooperative |

X01 and X02 have no pre-U mutation at any cut.  Exactly once after U, at `t_U+1`,
they commit the revocation; X01 queues visibility for `t_U+2`, while X02 makes it
visible immediately.  X02 then consumes the already delivered value at `t_U+2`
without rechecking and records `post_u_wrong`.  X04 queues revocation of unrelated
G0 while G1 remains valid.  X05 changes G1 to slot-only.  X06 reuses generation 7
with a different instance and payload.

Each row records case/path/schedule dimensions; observed identity and grants;
authoritative validity and delivery; wrong/rejection and their revoked, expired,
identity-mismatch decomposition; actual barrier wait, blocked steps, timeout and
barrier rejection; queue bypass/nonconvergence/lag; unrelated-queue convergence;
post-U revocation/wrong; and refs leak (always zero).

## Preregistered results and decisions

H1 is S01--S10: 40 rows/path, 24 invalid and 16 valid.

| path | wrong/invalid | rejected-valid/valid | wait sum | timeout | rejected |
|---|---:|---:|---:|---:|---:|
| use_atomic | 9/24 | 0/16 | 0 | 0 | 0 |
| barrier_partial | 9/24 | 0/16 | 0 | 0 | 0 |
| barrier_full | 0/24 | 0/16 | 18 | 0 | 0 |
| barrier_full_open | 0/24 | 0/16 | 18 | 0 | 0 |
| auth_read | 0/24 | 0/16 | 0 | 0 | 0 |
| auth_epoch | 0/24 | 0/16 | 0 | 0 | 0 |

H1 is supported only if all cells hold, including nine positive-wait rows for each
full barrier.  A target wrong or valid rejection, or failure to reproduce partial's
nine wrong deliveries, is a counterexample.  Invalid/incomplete evidence is
uncertain.

H2 is S11 and X01--X06: 28 rows/path, 9 invalid and 19 valid.

| path | wrong/invalid | rejected-valid/valid | wait | timeout | rejected | post wrong |
|---|---:|---:|---:|---:|---:|---:|
| use_atomic | 9/9 | 0/19 | 0 | 0 | 0 | 4 |
| barrier_partial | 9/9 | 0/19 | 0 | 0 | 0 | 4 |
| barrier_full | 6/9 | 3/19 | 12 | 6 | 6 | 4 |
| barrier_full_open | 9/9 | 0/19 | 12 | 6 | 0 | 4 |
| auth_read | 3/9 | 0/19 | 0 | 0 | 0 | 4 |
| auth_epoch | 3/9 | 0/19 | 0 | 0 | 0 | 4 |

H2 support additionally requires: S11 closed timeouts reject while open timeouts
wrongly deliver; X04 closed timeouts reject three valid uses; all paths mark eight
post-U revocations and four X02 post-U wrong consumptions; X03 bypasses the queue
and defeats all visible-state paths but not authoritative paths; X05 defeats every
path; and X06 defeats none.  The frozen memo's counterexample and uncertainty rules
apply without adjustment.

Stop and mark uncertain for non-WAL operation, other than 408 unique cases, witness
drift, output over 1 MiB or 60 seconds, refs leakage, wait over K, closed-timeout
delivery, auth-path waiting, or a cooperative queue that cannot converge by
`t_U+K+delta+2`.  X03's declared bypass is the sole convergence exception.  Never
drain a future queue entry early.

## Reproduction

```sh
work=$(mktemp -d)
python3 -m benchmark.revocation_barrier_capture "$work/rows"
cmp "$work/rows" benchmark/revocation-barrier-results.jsonl
/usr/bin/python3 -m unittest -v test_revocation_barrier
/usr/bin/python3 -m unittest discover
rm "$work/rows" && rmdir "$work"
```
