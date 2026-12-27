# Pin authority results

## Result

Both preregistered layers are **SUPPORTED** in this deterministic model. Combining
a conditional pin with an authoritative U-point read or a complete visibility
barrier eliminated the delayed-revocation U-point deliveries while retaining the
pin's deferral of cooperative identity writes. The mechanisms remain separable:
the pin changes object identity availability and the authorization mechanism
changes grant acceptance. Neither removes release/crash costs or the causal
boundary after U.

The archive contains 400 compact, sorted-key JSONL rows (5 paths × 20 scenarios
× 4 cuts), is 404324 bytes, and has SHA-256
`0352b5bf787de635198688b29e603e39ef435acb0502b9c6891dd71c0ce3e731`.

## H1: in-scope sufficiency

| path | invalid/valid | wrong | rejected valid | deferred/hold | barrier wait | leak/release reject |
|---|---:|---:|---:|---:|---:|---:|
| pin_auto | 18/26 | 15 | 0 | 15/41 | 0 | 0/0 |
| pin_atomic_visible | 18/26 | 9 | 0 | 15/41 | 0 | 0/0 |
| pin_atomic_auth | 18/26 | 0 | 0 | 15/41 | 0 | 0/0 |
| pin_atomic_barrier | 18/26 | 0 | 0 | 15/41 | 18 | 0/0 |
| use_atomic_auth | 24/20 | 0 | 0 | 0/0 | 0 | 0/0 |

The visible baseline reproduced all nine preregistered delayed-revocation wrong
deliveries; the unguarded automatic baseline reproduced 15. The authoritative
and barrier combinations had none. Both pin combinations deferred 15 writes and
held for 41 logical steps. In S03–S05 the three U-pre cuts remained valid under
the pin but were invalid without it, explaining the six-row denominator shift.
Barrier waits were exactly 3×1 + 3×2 + 3×3 = 18 logical steps; authoritative
reads waited zero under the single-transaction-domain assumption.

## H2: negative cases, costs, and boundaries

| path | wrong | rejected valid | leak | release reject | starvation | wait/timeout | post-U wrong |
|---|---:|---:|---:|---:|---:|---:|---:|
| pin_auto | 12 | 0 | 10 | 0 | 12 | 0/0 | 4 |
| pin_atomic_visible | 6 | 0 | 13 | 3 | 12 | 0/0 | 4 |
| pin_atomic_auth | 0 | 0 | 13 | 3 | 12 | 0/0 | 4 |
| pin_atomic_barrier | 3 | 3 | 13 | 3 | 12 | 9/3 | 4 |
| use_atomic_auth | 0 | 0 | 0 | 0 | 0 | 0/0 | 4 |

H2a is supported: authority removed U-point wrong delivery but left the pin paths'
13 leaked refs, three rejected releases, 12 starvation steps, and three unapplied
crash-blocked writes. Automatic release had three cross-incarnation releases.

H2b is supported: generation reuse did not penetrate the strict composite guard;
slot-only downgrade penetrated only the non-atomic automatic read (two wrong
deliveries). This does not repair or retest a design that intentionally permits
slot-only atomic binding.

H2c is supported: the unrelated G0 queue in X03 caused the closed barrier to wait
six steps, time out three times, and falsely reject three valid reads. Together
with N04 its H2 wait was nine. Authoritative reads did not wait.

H2d is supported: X05's uncooperative queue bypass produced three wrong deliveries
in auto, visible, and barrier paths, while both authoritative-read paths rejected
the revoked grant. H2e is supported: every path recorded four U+1 revocations and
four stale effects at U+2. No U-point mechanism can anticipate that later commit.

Across the complete archive there are 45 U-point wrong rows and three valid
rejections. `wrong` denotes violation of current U-point validity, not payload
corruption; most wrong rows still delivered `A`.

## Reproduction

```sh
work=$(mktemp -d)
python3 -m benchmark.pin_authority_capture "$work/rows"
cmp "$work/rows" benchmark/pin-authority-results.jsonl
/usr/bin/python3 -m unittest -v test_pin_authority
/usr/bin/python3 -m unittest -v test_pin_scope test_revocation_barrier test_consume_revalidation test_validity_audit
rm "$work/rows" && rmdir "$work"
```

The capture publishes through an exclusive temporary file and atomic rename,
rejects non-400 or over-1-MiB output, and removes partial data after an exception.
The test independently fixes the complete 20-scenario configuration, four-cut
row patterns, path-specific delivery/validity/wait outcomes, cost diagnostics,
SQL authorization predicates, and layer totals rather than importing the
runner's matrix constants.

## Deviations and limits

There were no deviations from the frozen row count, predicates, schedule, or
three-state criteria. Diagnostic details are as follows. `queue_bypass`,
`revocation_never_visible`, `revocation_lag_steps`, and `other_queue_converged`
are measured from committed grant/queue state and DB-recorded revocation/visible
steps, not scenario labels. Their measured values match the frozen archive, so
the 400 rows, 404324 bytes, and SHA-256 remain unchanged.

`post_u_wrong` is intentionally gated to the registered X04 U-after causal
boundary: U delivered, U2 consumed/effected that value, a post-U revocation
occurred, and the U2 witness found the consumption stale. This yields 20 rows
(four per path). An ungated literal stale-effect count would additionally include
the 45 rows already wrong at U, yielding 65; those 45 remain accounted by
`wrong`, not duplicated into this diagnostic. The after-U event is applied only
after the U read and U2 decision, and before conditional release; X04 retains its
specified U+1 commit before the U2 witness.

Unverified boundaries are real threads/processes, crash recovery, network or
replication delay, clocks, authority in another transaction domain, unbounded
delta, multi-object transactions, real authentication, starvation probability,
wall-clock latency, throughput, and production safety. Logical waits are integer
schedule steps. The zero-wait result for authoritative reads depends on reading
authoritative state in the same transaction domain as consumption.
