# Revocation-barrier result

## Result

The deterministic 408-case run supports H1 and H2's row-level assertions.  Within
the cooperative, object-bound, bounded-lag model, a complete barrier and both
same-transaction authoritative reads eliminated delayed-revocation delivery.  The
complete barrier paid 18 logical wait steps.  The authoritative reads paid no
modeled wait because authoritative state is assumed locally readable in the same
transaction.

H1 (40 rows per path; witness measured 24 invalid and 16 valid):

| path | wrong/invalid | rejected valid/valid | wait | timeout | barrier reject |
|---|---:|---:|---:|---:|---:|
| use_atomic | 9/24 | 0/16 | 0 | 0 | 0 |
| barrier_partial | 9/24 | 0/16 | 0 | 0 | 0 |
| barrier_full | 0/24 | 0/16 | 18 | 0 | 0 |
| barrier_full_open | 0/24 | 0/16 | 18 | 0 | 0 |
| auth_read | 0/24 | 0/16 | 0 | 0 | 0 |
| auth_epoch | 0/24 | 0/16 | 0 | 0 | 0 |

H1 verdict: **support**.  Both visible-state controls reproduce nine delayed
revocation deliveries, while all three target paths have no wrong delivery or
valid rejection.  The full barrier's nine positive-wait rows total 18 steps.

H2 (28 rows per path; witness measured 12 invalid and 16 valid):

| path | wrong/invalid | rejected valid/valid | wait | timeout | barrier reject | post-U wrong |
|---|---:|---:|---:|---:|---:|---:|
| use_atomic | 9/12 | 0/16 | 0 | 0 | 0 | 4 |
| barrier_partial | 9/12 | 0/16 | 0 | 0 | 0 | 4 |
| barrier_full | 6/12 | 3/16 | 12 | 6 | 6 | 4 |
| barrier_full_open | 9/12 | 0/16 | 12 | 6 | 0 | 4 |
| auth_read | 3/12 | 0/16 | 0 | 0 | 0 | 4 |
| auth_epoch | 3/12 | 0/16 | 0 | 0 | 0 | 4 |

H2 verdict: **support, with the preregistered denominator discrepancy below**.
S11 demonstrates bounded-wait closed rejection versus open wrong delivery.  X04
turns an unrelated future queue item into three false rejections for the closed
barrier.  X01/X02 never wait for a not-yet-committed revocation; all paths record
eight post-U revocations and X02 records four wrong later consumptions.  X03 defeats
visible-state mechanisms when the writer bypasses the queue, X05 defeats all paths
because slot-only binding is outside the identity contract, and X06 does not
deliver through the composite guard.

## Frozen-design discrepancy

The design's H2 aggregate table labels the layer `9 invalid + 19 valid`.  Its own
row-level table says X06 is authoritative-invalid for the three pre-U cuts, and the
frozen witness contract agrees: generation reuse changes slot 1 to `('B',2,7)`.
Together with S11, X03, and X05, this produces 12 invalid and 16 valid rows.  No
numerator or behavioral assertion changes: wrong counts, valid-rejection counts,
waits, timeouts, barrier rejections, and post-U counts all exactly match the frozen
table.  The experiment preserves the authoritative witness instead of relabeling
X06 to make the aggregate denominator fit.

## Evidence and reproduction

The archive is 408 lines, 317749 bytes, SHA-256
`eb93de7fd01a7b252433dab4bf75a7244b7fdc54a957feeb4f298d9c9956e479`.
Rows are compact sorted-key JSON in path, scenario, cut order.

```sh
work=$(mktemp -d)
python3 -m benchmark.revocation_barrier_capture "$work/rows"
cmp "$work/rows" benchmark/revocation-barrier-results.jsonl
/usr/bin/python3 -m unittest -v test_revocation_barrier
/usr/bin/python3 -m unittest discover
rm "$work/rows" && rmdir "$work"
```

This result does not validate threads or processes, crashes, distributed replicas,
unbounded propagation, wall-clock latency, throughput, starvation, identity
authentication, production safety, or an SLA.  Delta and wait are integer schedule
steps.  Authoritative reads require the authority to be readable in the delivery
transaction.  With physical separation, only the bounded barrier remains modeled;
without a lag bound it cannot provide bounded completion.  The experiment also
does not make a content-corruption claim: delayed-revocation wrong deliveries carry
the expected `A` payload but violate current authorization validity.
