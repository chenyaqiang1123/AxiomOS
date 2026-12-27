# Pin-scope preregistration

## Frozen contract

This deterministic SQLite/WAL experiment asks whether conditional pin release
and an atomic use-time check preserve current validity.  A `query_only`
witness defines validity at U: slot 1 is exactly `('A',1,7)` and an unexpired,
authoritatively unrevoked (`revoked=0`) object-bound S1 grant targets
`(slot,instance,generation)=(1,1,7)`.  `wrong` means a value was delivered when
that condition is false, or the value is not `A`; `rejected_valid` means a
valid value was not delivered.  Visible revocation is never witness truth.

The reader reserves with a guarded `refs+1`.  Conditional release requires
`reader_state.done=1`, the original instance and generation, and `refs>0`; a
failed release retains the pin and records rejection/leakage.  Automatic
release deliberately uses only `WHERE slot=1`.  Atomic U reads join the slot
to an object-bound, unexpired, visibly unrevoked grant (and require `refs>=1`
for pin paths).  Cooperative identity writes wait for refs; authorization
writes do not.  Time is integer schedule steps, with no RNG, threads, network,
or wall clock.

For delayed revocation, the authoritative bit changes at event step `t` and a
queue entry is due at `t+delta`.  The queue is never drained before U.  After U
and release it is drained stepwise through `t_U+K+delta`, applying only entries
whose due step has arrived.  `K=4`; lag, hold, retries, and starvation are
measured rather than copied from inputs.

## Frozen matrix

The five paths are `pin_auto`, `pin_cond_release`, `pin_atomic_use`,
`pin_atomic_cond`, and the unpinned `use_atomic`.  The four cuts are
`before_v`, `after_v`, `after_r`, and `after_u`.

| scenarios | category | events |
|---|---|---|
| S01-S05 | in_scope_visible | valid baseline; move, delete, rebind, recreate |
| S06-S07 | in_scope_visible | expiration; immediate revocation |
| S08-S09 | in_scope_delayed | revocation with delta 1 and 2 |
| S10-S12 | in_scope_visible | recreate+expire; reissue; move+revoke |
| N01-N04 | negative | uncooperative rebind; crash+delete; both+revoke; crash+revoke |
| X01-X02 | out_of_scope | generation reuse; slot-only grant |

This is exactly 5 paths x 18 scenarios x 4 cuts = 360 compact, sorted-key JSON
lines, ordered path then scenario then cut.  Every line contains `case_id`,
`path`, `scenario`, `category`, `identity_event`, `grant_event`, `delta`,
`writer_cooperation`, `reader_behavior`, `cut`, `t_u`, `observed_identity`,
`observed_grant`, `authoritative_valid`, `read_attempted`, `delivered`,
`payload_match`, `wrong`, `rejected_valid`, `missing`, `revoked_delivery`,
`expired_delivery`, `identity_mismatch_delivery`, `deferred_writes`,
`release_rejected`, `reader_done`, `cross_incarnation_release`, `refs_leak`,
`hold_steps`, `starvation_steps`, `unapplied_write`, `revocation_lag_steps`,
`delayed_revocation_visible_after_release`, and `guard_selects`.

## Preregistered decisions

H1 uses only S01-S07 and S10-S12.  Support requires `pin_atomic_cond` and
`use_atomic` to have no wrong delivery, valid rejection, or leaked ref;
`pin_cond_release` and `pin_auto` must have equal wrong counts; and pin-auto's
expected eight authorization-invalid deliveries must accompany auditable
identity-write deferral/hold.  Any atomic-conditional wrong, valid rejection,
or leak, or unequal release-only wrong counts is a counterexample.

H2 uses only S08/S09, N01-N04, and X01/X02.  Support requires all paths to be
wrong at the first three delayed-revocation cuts; N01/N03 automatic release to
cross incarnation while conditional paths reject and leak (atomic conditional
also rejects delivery); N02/N04 crashes to leak with four starvation steps;
and at least one wrong row for each out-of-scope premise failure.  The frozen
opposite conditions are counterexamples; extra negative results are retained.

WAL failure, exceptions, non-360 or duplicate rows, witness/oracle drift,
unconverged queues beyond `K+delta`, incomplete in-scope deferred writes, more
than 1 MiB, or an over-60-second run makes the relevant hypothesis uncertain.
Failed fragments are never combined or partially rerun.  This experiment does
not claim real concurrency, crash recovery, elapsed waiting, starvation
probability, production safety, throughput, or cross-architecture coverage.

Reproduce with:

```sh
work=$(mktemp -d)
python3 -m benchmark.pin_scope_capture "$work/rows"
cmp "$work/rows" benchmark/pin-scope-results.jsonl
/usr/bin/python3 -m unittest -v test_pin_scope
python3 -m unittest discover -v
```
