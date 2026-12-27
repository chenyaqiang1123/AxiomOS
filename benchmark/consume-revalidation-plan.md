# Consume revalidation: frozen protocol

This protocol is preregistered before measurement. It models a value read at U,
rechecked at U2, and recorded at a later simulated effect point. It does not
model a real external effect.

## Contract and schedule

The standard-library SQLite database uses WAL and separate reader, writer, and
`query_only=ON` witness connections. Tables are `slots`, `grants`,
`revoke_queue`, and model-only `effects`. Initial objects are slot 1
`('A',1,7)` and slot 2 `('X',9,3)`, with matching object-bound grants G1 and G0.

A revoke sets authoritative `revoked=1` and increments `rev_epoch`. Delta zero
also sets the visible bit and epoch. A cooperative delayed writer queues the
grant for `t_e+delta`; X06 deliberately bypasses that queue. `drain(step)` may
apply only queue entries whose due step is at most `step`.

U is step 1. U2 is step 3, except that the barrier may wait, producing
`t_U2_actual=3+wait_steps`. The effect is the following step. Within a step the
order is drain, read/witness, then event. Thus event 1 follows U, event `u2`
follows the actual U2 decision, and event `effect` follows effect bookkeeping.
X01 and X02 anchors move with a barrier wait.

U and U2 use the object-bound slots/grants join with subject S1, slot 1,
identity `(1,7)`, lease strictly after the read step, and either the visible or
authoritative revocation predicate. The witness independently checks slot
`('A',1,7)` and an unrevoked, unexpired, matching object grant. It never uses a
consumer result or `revoked_visible`.

`wrong_delivery_at_U` concerns only U. `effect_executed` equals the U2 consume
decision. `consumed_stale` means an executed effect is authoritatively invalid
at the actual effect point. `effect_after_revocation` samples G1 before the
effect. Identity and expiry are mutually exclusive stale decompositions.
Unavailable U2 fails closed. A barrier waits at most K=2; timeout rejects.

## Paths

| Path | U predicate | U2 action |
|---|---|---|
| `blind_consume` | visible | none |
| `auth_u_blind_consume` | authoritative | none |
| `revalidate_u2` | visible | visible recheck |
| `revalidate_u2_auth_read` | visible | authoritative recheck |
| `revalidate_u2_barrier` | visible | drain/wait K=2, visible recheck |

## Scenarios

| ID | Layer | Event and anchor | delta |
|---|---|---|---:|
| S01 | H1 | none | 0 |
| S02 | H1 | revoke G1 at 0 | 0 |
| S03 | H1 | revoke G1 at 0 | 2 |
| S04 | H1 | revoke G1 after U | 0 |
| S05 | H1 | revoke G1 after U | 3 |
| S06 | H1 | set G1 lease to 2 at 0 | 0 |
| X01 | H2 | revoke G1 after actual U2 | 0 |
| X02 | H2 | revoke G1 after effect | 0 |
| X03 | H2 | rebind slot 1 after U | 0 |
| X04 | H2 | U2 unavailable | 0 |
| X05 | H2 | revoke unrelated G0 after U | 5 |
| X06 | H2 | uncooperative G1 revoke after U | 1 |

## Frozen row oracle

Columns are AU,D,WU,AU2,ATT,BLK,ST,ER,IM,EX,RJ,FR,WT,BS,TO,RBB.
Values omitted by grouping are zero. Every group expands over the named paths.

| Scenario/path | Nonzero values (D is A unless AU prevents delivery) |
|---|---|
| S01 all | AU=AU2=D=1; revalidators ATT=1 |
| S02 all | all zero, D=None |
| S03 BC | D=WU=ST=ER=1 |
| S03 AB | all zero, D=None |
| S03 RU/RA/RB | D=WU=ATT=BLK=RJ=1 |
| S04 BC/AB | AU=D=ST=ER=1 |
| S04 RU/RA/RB | AU=D=ATT=BLK=RJ=1 |
| S05 BC/AB | AU=D=ST=ER=1 |
| S05 RU | AU=D=ATT=ST=ER=1 |
| S05 RA | AU=D=ATT=BLK=RJ=1 |
| S05 RB | AU=D=ATT=BLK=RJ=WT=BS=1 |
| S06 BC/AB | AU=D=ST=EX=1 |
| S06 RU/RA/RB | AU=D=ATT=BLK=RJ=1 |
| X01 BC/AB | AU=AU2=D=ST=ER=1 |
| X01 RU/RA/RB | AU=AU2=D=ATT=ST=ER=1 |
| X02 BC/AB | AU=AU2=D=1 |
| X02 RU/RA/RB | AU=AU2=D=ATT=1 |
| X03 BC/AB | AU=D=ST=IM=1 |
| X03 RU/RA/RB | AU=D=ATT=BLK=RJ=1 |
| X04 BC/AB | AU=AU2=D=1 |
| X04 RU/RA/RB | AU=AU2=D=ATT=RJ=FR=1 |
| X05 BC/AB | AU=AU2=D=1 |
| X05 RU/RA | AU=AU2=D=ATT=1 |
| X05 RB | AU=AU2=D=ATT=RJ=FR=TO=RBB=1; WT=2,BS=3 |
| X06 BC/AB | AU=D=ST=ER=1 |
| X06 RU/RB | AU=D=ATT=ST=ER=1 |
| X06 RA | AU=D=ATT=BLK=RJ=1 |

H1 supports the hypothesis only if authoritative and barrier U2 paths have zero
stale effects and false rejects, visible U2 misses S05, and blind totals are
4/5 and 3/4. H2 supports the boundary claims only if X01 is stale after revoke
on all paths, X02 is not, X03–X06 match the oracle, and authoritative U2 has
exactly one stale result overall (X01). A target-path H1 stale effect or false
reject is a counterexample. WAL failure, witness/oracle drift, non-60 output,
duplicate IDs, early drain, wait>K, effect/accounting mismatch, failed
cooperative convergence, output over 1 MiB, or runtime over 60 seconds makes the
result uncertain and stops the run.

Each of 60 scenario→path rows contains the 41 fields specified by the design:
IDs/classification, event parameters and times, two observed identities, three
witness validity values, delivery/effect/error values, revalidation/rejection
costs, and queue/causality diagnostics. JSON is compact and key-sorted.

Reproduce with:

```sh
work=$(mktemp -d)
python3 -m benchmark.consume_revalidation_capture "$work/rows"
cmp "$work/rows" benchmark/consume-revalidation-results.jsonl
/usr/bin/python3 -m unittest -v test_consume_revalidation
```

The experiment does not establish production safety, real concurrency,
crash/network behavior, cross-domain atomicity, exactly-once effects, latency,
throughput, or an unbounded-delay completion guarantee.
