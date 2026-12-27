# Pin authority preregistration

## Question and frozen contract

This experiment asks whether a conditional object pin combined with either an
authoritative U-point read or a complete revocation barrier preserves the pin's
identity-write deferral while eliminating delayed-revocation delivery.  It is a
deterministic SQLite WAL model, not a performance or production-safety claim.
Reader, writer, and read-only (`query_only=ON`) witness use separate connections.

State consists of `slots`, object-bound `grants`, `revoke_queue`, `reader_state`,
and DB-recorded `effects`.  The initial object is `(slot=1,payload=A,instance=1,
generation=7,refs=0)` and G1 grants S1 that exact object until step 10.  Four pin
paths reserve with one `BEGIN IMMEDIATE` guarded `refs+1`; `use_atomic_auth` does
not pin. Cooperative identity writes are deferred while refs is positive, but
grant changes never wait. Deferred retries repeat only the identity half.

Revocation sets authoritative `revoked` immediately. For delta zero it also sets
`revoked_visible`; otherwise a cooperative writer queues visibility for
`event_step+delta`. Drain never processes a later due step. Uncooperative delayed
revocation bypasses the queue. The U witness requires the original slot and an
unrevoked, unexpired, strictly `object_ref` grant for `(1,7,1)`.

All atomic reads use that strict composite JOIN. `pin_atomic_visible` tests
`revoked_visible=0`; `pin_atomic_auth` and `use_atomic_auth` test `revoked=0`.
`pin_atomic_barrier` waits at most K integer steps for the whole queue, then uses
the visible predicate; timeout is fail-closed. `pin_auto` reads slot 1 after a
successful reservation without authorization validation. Time is logical only.

Normal readers mark done and release. Conditional paths release only the original
incarnation with positive refs and `done=1`; automatic release addresses slot 1.
Crash readers neither mark done nor release. U evidence precedes after-U events;
X04 revokes at U+1 and records any delivered value in `effects` at U+2. Final
queue convergence occurs only after U/U2 evidence.

`wrong = delivered AND (!authoritative_valid OR delivered != A)`;
`rejected_valid = authoritative_valid AND !delivered`. `post_u_wrong` is the
number of rows in the registered U-after boundary where U delivered, U2 consumed
that value into `effects`, and the U2 witness found it stale. It is gated by a
post-U revocation and never retroactively changes U-point `wrong`. The ungated
literal U2 stale-effect count would also include the 45 rows already wrong at U,
so it would be 65 rather than the frozen diagnostic value 20.

## Frozen matrix and order

Output order is path, scenario, cut. Paths are `pin_auto`,
`pin_atomic_visible`, `pin_atomic_auth`, `pin_atomic_barrier`, and
`use_atomic_auth`. Cuts are `before_v`, `after_v`, `after_r`, `after_u`.

| IDs | identity/grant | delta/K | writer/reader | layer |
|---|---|---:|---|---|
| S01 | none/valid | 0/4 | coop/normal | H1 |
| S02 | move/valid | 0/4 | coop/normal | H1 |
| S03 | delete/valid | 0/4 | coop/normal | H1 |
| S04 | rebind/valid | 0/4 | coop/normal | H1 |
| S05 | recreate/valid | 0/4 | coop/normal | H1 |
| S06 | none/expired | 0/4 | coop/normal | H1 |
| S07 | none/revoked | 0/4 | coop/normal | H1 |
| S08 | none/revoked | 1/4 | coop/normal | H1 |
| S09 | none/revoked | 2/4 | coop/normal | H1 |
| S10 | move/revoked | 3/4 | coop/normal | H1 |
| S11 | none/reissued | 0/4 | coop/normal | H1 |
| N01 | rebind/valid | 0/4 | uncoop/normal | H2 |
| N02 | delete/valid | 0/4 | coop/crash | H2 |
| N03 | rebind/revoked | 0/4 | uncoop/crash | H2 |
| N04 | none/revoked | 1/4 | coop/crash | H2 |
| X01 | reuse/valid | 0/4 | coop/normal | H2 |
| X02 | rebind/slot_only | 0/4 | coop/normal | H2 |
| X03 | none/other_revoke | 3/2 | coop/normal | H2 |
| X04 | none/future_revoke | 1/4 | coop/normal | H2 |
| X05 | none/revoked | 1/4 | uncoop/normal | H2 |

This is 5 × 20 × 4 = 400 rows. Each row contains exactly these 44 fields:
`case_id`, `path`, `scenario`, `category`, `identity_event`, `grant_event`,
`delta`, `wait_cap_k`, `writer_cooperation`, `reader_behavior`, `binding`, `cut`,
`t_u`, `observed_identity`, `observed_grant`, `authoritative_valid`,
`read_attempted`, `delivered`, `payload_match`, `wrong`, `rejected_valid`,
`missing`, `revoked_delivery`, `expired_delivery`, `identity_mismatch_delivery`,
`deferred_writes`, `release_rejected`, `reader_done`, `cross_incarnation_release`,
`refs_leak`, `hold_steps`, `starvation_steps`, `unapplied_write`,
`barrier_wait_steps`, `blocked_steps`, `barrier_timeout`, `rejected_by_barrier`,
`queue_bypass`, `revocation_never_visible`, `revocation_lag_steps`,
`other_queue_converged`, `post_u_revocation`, `post_u_wrong`, and `guard_selects`.
JSON is compact with sorted keys and must remain below 1 MiB.

The propagation diagnostics are DB measurements: revocation commit and first
visible steps are recorded in `revocation_trace`; bypass/never-visible require
`revoked=1`, `revoked_visible=0`, and no queued row; unrelated-queue convergence
requires G0 revoked and visible with no queued row. Their values do not depend on
scenario labels.

## Preregistered row patterns and totals

For each four-cut string below, `I` means invalid, `W` wrong, `A/B` delivered,
and `-` absent. H1 pin-path invalid patterns are: S01/S02/S11 `....`; S03–S05
`I...`; S06–S10 `III.`. Their delivered/wrong baselines are S03–S05 `-AAA`,
S06–S10 pin-auto `AAAA` with `WWW.`, S08–S10 visible `AAAA` with `WWW.`, and
the authoritative paths `---A`. S08/S09/S10 barrier waits are `111.`, `222.`,
`333.`. No-pin S03–S05 are `III./---A`.

H1 totals per path are 44 rows. Pin paths have 18 invalid/26 valid and no-pin
24/20. Wrong totals are auto 15, visible 9, auth 0, barrier 0, no-pin auth 0.
Each pin path has 15 deferred writes and 41 hold steps. Barrier wait is 18; all
other waits are zero. Target paths have no valid rejection, leak, release reject,
starvation, or unapplied write.

H2 totals per path are 36 rows. Pin paths have 17 invalid/19 valid; no-pin has
21/15. Wrong totals are 12,6,0,3,0 in path order. N01–N04 auth and barrier each
have release-rejected 3, refs-leak 13, starvation 12, unapplied 3; auto has wrong
7, cross-incarnation 3, leak 10, starvation 12. X03 barrier has wait 6, timeout
3, rejected-by-barrier 3, valid rejection 3. Including N04, H2 barrier wait is 9.
X05 wrong is 3 for auto/visible/barrier and zero for authoritative reads. X04 has
four post-U revocations and four post-U wrong effects for every path.

## Decisions and stopping rules

H1 is supported only if both target paths have zero wrong/rejected-valid/leak,
identity deferral totals are 15/41, visible and auto baselines are exactly 9/15,
normal in-scope writes converge, and barrier wait is 18. H2 is supported only if
the release/leak/starvation costs, X02 strict binding, X03 false rejection, X05
bypass, and X04 causal boundary all match above. Any target wrong, timeout
delivery, silent release strengthening, or changed preregistered baseline is a
counterexample. WAL failure, non-400/duplicate output, witness drift, >1 MiB,
>60 seconds, premature drain, nonconvergent cooperative queue, or an independent
oracle mismatch makes the result indeterminate and stops the run.

The experiment does not cover threads/process races, crash recovery, networks,
replication, real time, cross-transaction authority, multi-object operations,
throughput, or production guarantees. Zero-wait authority assumes one readable
transaction domain; bounded barriers require delta ≤ K. U-point mechanisms
cannot prevent a causally later revocation followed by blind use.

## Reproduction

```sh
work=$(mktemp -d)
python3 -m benchmark.pin_authority_capture "$work/rows"
cmp "$work/rows" benchmark/pin-authority-results.jsonl
/usr/bin/python3 -m unittest -v test_pin_authority
/usr/bin/python3 -m unittest -v test_pin_scope test_revocation_barrier test_consume_revalidation test_validity_audit
rm "$work/rows" && rmdir "$work"
```
