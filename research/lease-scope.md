# Lease scope: authorization lifetime x object identity

## Result

The preregistered result does not support H1.  The frozen barrier applies only
revocations whose `due_step <= t_U`; consequently S08/S09 delayed revocations
remain invisible at U and produce six wrong deliveries even on
`use_atomic_barrier`.  The atomic query still prevents stale identity-bound
use in scope, but neither atomic path supplies the hypothesized revocation
property under propagation delay.  H2's generation-reuse prediction is also
not supported: X01 changes the instance and therefore cannot match G1's
compound object reference.

| path | wrong / invalid | rejected / valid | correct-payload wrong / wrong | revoked delivery | expired delivery | identity mismatch | deferred writes | lag steps |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| once | 18/27 | 0/21 | 16/18 | 10 | 2 | 6 | 0 | 9 |
| recheck | 12/27 | 0/21 | 11/12 | 8 | 1 | 3 | 0 | 9 |
| snapshot | 20/27 | 0/21 | 20/20 | 10 | 2 | 8 | 0 | 9 |
| pin | 12/19 | 0/29 | 12/12 | 10 | 2 | 0 | 12 | 9 |
| use_atomic | 6/27 | 0/21 | 6/6 | 6 | 0 | 0 | 0 | 9 |
| use_atomic_barrier | 6/27 | 0/21 | 6/6 | 6 | 0 | 0 | 0 | 9 |

These denominators contain the 12 non-X scenarios (48 rows per path).
`invalid` and `valid` are witness truth at U, so pin has a different split
because it defers cooperative identity writes.  Component columns are counts,
not mutually exclusive probabilities.  In particular, 71 of 74 in-scope
wrong deliveries retained payload `A`: unchanged bytes did not imply current
authorization.  No row leaked a ref, and all deferred writes and queued
revocations drained.  The lag column is measured by advancing the logical
step until the queue empties and the revoked grant becomes visible; it is not
copied from the scenario input.

The out-of-scope controls behaved as follows.  X02's slot-only grant let both
atomic paths deliver `B` before U, demonstrating why a grant must bind object
identity.  X03's uncooperative writer defeated pin after V/R.  X01 did not
defeat the atomic object-reference query and was deferred by pin; it did defeat
the earlier paths where the event preceded U.  That negative X01 result is
reported rather than adjusted away.

## Interpretation

Counterexample to H1: S08/S09 cause wrong delivery on both atomic paths at all
three pre-U cuts.  The barrier cannot apply their queued revocations early,
because their due steps are respectively one and two steps after U.  Thus the
registered condition "every in-scope barrier-atomic row has zero wrong and
zero rejected_valid" is false (6/27 wrong, 0/21 rejected-valid).  The earlier
paths also fail as predicted, while X02 and X03 confirm the two modeled
boundary failures.  Payload-preserving wrong delivery dominates, separating
authority failure from content corruption.

Counterexample to H2's reuse branch: the memo predicted that X01 generation reuse would fool all
six paths.  Under its simultaneously frozen identity `(instance,generation)`
and grant target `(instance,generation)`, changing `(1,7)` to `(2,7)` cannot
match an object-bound G1 target `(1,7)`.  Thus X01 is a counterexample to that
specific prediction.

Uncertainty: this was one deterministic macOS arm64 functional capture.  It
does not verify Linux's 512 MiB boundary, Linux x86-64/arm64 byte identity, or
the concurrency and distributed-system properties listed below.

## Deviations from the design memo

The memo says X01 all-path failure, but that conflicts with its compound
identity and grant binding; the implementation retains both fields and reports
the observed rejection.  It also describes X02 all-four-cut failure, while an
`after_u` event causally occurs after truth and delivery at U; after-U rows are
therefore valid.  Similarly cooperative pin defers X01/X02 identity writes.
Finally, X03 makes the compound release guard fail by construction; the model
records that boundary breach, then releases the still-owned ref by slot to
keep teardown auditable rather than leak it.  The matrix remains exactly 360
rows and all deviations are visible in raw evidence.  The revocation barrier
is implemented literally as the memo freezes it: immediately before U it
applies only queued entries with `due_step <= t_U`.  It does not force future
S08/S09 entries visible to preserve the hypothesis.

## Reproduction and provenance

Archive: `benchmark/lease-scope-results.jsonl`, 360 lines, 215281 bytes,
SHA-256 `b6d8dd8da767aca21f264cfcc4178a570cd6dc34596f978621d5bcd2b8eb184d`.

```sh
work=$(mktemp -d)
python3 -m benchmark.lease_scope_capture "$work/rows"
cmp "$work/rows" benchmark/lease-scope-results.jsonl
python3 -m unittest -v test_lease_scope
rm "$work/rows" && rmdir "$work"
```

Capture environment: macOS 27.2.1 arm64; Python 3.9.6; SQLite 3.54.0.  The
harness uses only the standard library, no random source, and no wall clock.

## Not verified

No real threads/process races, crash recovery, network or replication delay,
clock skew, authentication, writer starvation, lock-wait behavior,
multi-object transaction, performance load, or production system was tested.
Delta is a schedule-step model, not latency.  This run does not establish
Linux resource-limit compliance, dual-architecture CI, error probability, or
claims about any vendor cache, memory, or serving implementation.
