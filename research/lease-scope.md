# Lease scope: authorization lifetime x object identity

## Result

The preregistered in-scope result supports H1 and H2 in this deterministic
model.  A U-point query that atomically binds grant and identity, preceded by a
revocation barrier, produced neither wrong delivery nor rejection of a valid
read.  Every pre-use validation path failed when authorization ended without
an identity change, and the same U-point query without a barrier failed under
delayed revocation.  This is a sufficiency result for the model, not a
production safety or necessity proof.

| path | wrong / invalid | rejected / valid | correct-payload wrong / wrong | revoked delivery | expired delivery | identity mismatch | deferred writes | lag steps |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| once | 18/27 | 0/21 | 16/18 | 10 | 2 | 6 | 0 | 9 |
| recheck | 12/27 | 0/21 | 11/12 | 8 | 1 | 3 | 0 | 9 |
| snapshot | 20/27 | 0/21 | 20/20 | 10 | 2 | 8 | 0 | 9 |
| pin | 12/19 | 0/29 | 12/12 | 10 | 2 | 0 | 12 | 9 |
| use_atomic | 6/27 | 0/21 | 6/6 | 6 | 0 | 0 | 0 | 9 |
| use_atomic_barrier | 0/27 | 0/21 | 0/0 | 0 | 0 | 0 | 0 | 9 |

These denominators contain the 12 non-X scenarios (48 rows per path).
`invalid` and `valid` are witness truth at U, so pin has a different split
because it defers cooperative identity writes.  Component columns are counts,
not mutually exclusive probabilities.  In particular, 65 of 68 in-scope
wrong deliveries retained payload `A`: unchanged bytes did not imply current
authorization.  No row leaked a ref, and all deferred writes and queued
revocations drained.

The out-of-scope controls behaved as follows.  X02's slot-only grant let both
atomic paths deliver `B` before U, demonstrating why a grant must bind object
identity.  X03's uncooperative writer defeated pin after V/R.  X01 did not
defeat the atomic object-reference query and was deferred by pin; it did defeat
the earlier paths where the event preceded U.  That negative X01 result is
reported rather than adjusted away.

## Interpretation

Support: S06--S08 cause wrong delivery on each pre-use path; S08/S09 cause
`use_atomic` wrong delivery; the barrier path has 0/27 wrong among invalid and
0/21 rejected among valid rows.  X02 and X03 confirm the two modeled boundary
failures.  Payload-preserving wrong delivery dominates, separating authority
failure from content corruption.

Counterexample: the memo predicted that X01 generation reuse would fool all
six paths.  Under its simultaneously frozen identity `(instance,generation)`
and grant target `(instance,generation)`, changing `(1,7)` to `(2,7)` cannot
match an object-bound G1 target `(1,7)`.  Thus X01 is a counterexample to that
specific prediction, not to H1's in-scope sufficiency claim.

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
rows and all deviations are visible in raw evidence.

## Reproduction and provenance

Archive: `benchmark/lease-scope-results.jsonl`, 360 lines, 215305 bytes,
SHA-256 `8a1c483ba19ad5c4953ddcf5d8cc0a0ff5960d46c45f49803298779772a81cbf`.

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
