# Validity contract executable audit

## Purpose and boundary

`benchmark.validity_audit` turns the C1–C15 archive-facing checks into a read-only executable audit.
It covers the existing #22–#25 JSONL archives, consume-revalidation #28, pin-authority #30, pin-revalidate #35, and pin-revalidate-faults #38; it does not generate samples or invoke SQLite.
The checker compares row algebra, schemas, unique keys, stratified denominators, byte counts, and SHA-256 values.
Its expectations are explicit constants; they are not inferred from the rows being checked.

Passing means that the archived fields are internally consistent with the published summaries.
It does **not** mean that the database, SQL predicates, or independent witness were rerun.
In particular, witness independence, `query_only`, and transaction-domain premises require source review or a DB rerun.

## Running

```sh
python3 -m benchmark.validity_audit
python3 -m benchmark.validity_audit --json
python3 -m benchmark.validity_audit --archives '#24' '#25'
python3 -m benchmark.validity_audit --archives '#30'
python3 -m benchmark.validity_audit --archives '#28'
python3 -m benchmark.validity_audit --archives '#35'
python3 -m benchmark.validity_audit --archives '#38'
/usr/bin/python3 -m unittest -v test_validity_audit
```

Exit status 0 means no `FAIL`; `NOT_CHECKABLE` does not fail the audit.
Status 1 means at least one executable check failed, and status 2 means an argument or file-read error.
The JSON form contains `ok`, `totals`, and the complete structured `checks` array.

## Clause matrix

| Clause | #22–#25 | #30 / #35 compositions | Archive boundary |
|---|---|---|---|
| C1–C3 truth/read | existing algebra and result patterns | truth/effect algebra, H1/H2 and path totals, wrong/stale distinctions | witness connection/SQL and atomicity need rerun |
| C4–C7 guards/barrier | existing guard, lag, wait and timeout checks | binding/bypass and X03–X06 wait, timeout, rejection and authority branches | schedule-derived cost is not wall time |
| C8 transaction domain | not checkable | not checkable | physical separation unmodeled |
| C9 post-U boundary | #25 executable scope check | per-path totals, X01 window and X06 post-U gating | causal premise remains documented |
| C10 pin/release | #24 executable release checks | deferral/hold and X03 leak/reject costs | implementation needs rerun |
| C11–C12 payload/scope | existing algebra and boundaries | payload algebra; model scope not checkable | production/distributed scope remains a premise |

Every result records an id, clause, archive, result, checkability, evidence, missing fields, and provenance.
`archive-algebra` identifies direct row checks.
`derived-from-schedule` identifies cost or lag values computed by the experimental schedule.
`doc-only` identifies premises that a JSONL archive cannot establish.

#28 adds consume/effect truth algebra, H1/H2 and overall path totals, U/U2 witness
counts, the frozen H1 criterion, and explicit X01–X06 boundary checks. These
remain archive algebra; they do not rerun SQLite or establish witness independence.
C13 is a claim-boundary clause: its archive-facing evidence is covered by these
#28 checks and the explicit NOT_CHECKABLE disclosures; the audit still does not
rerun the database, external effect, or witness.
C14 is likewise a claim-boundary clause: its archive-facing composition evidence is
covered by the #35 checks and explicit NOT_CHECKABLE disclosures; the audit still
does not rerun the database, external effect, or witness.
C15 is the #38 claim-boundary clause: the existing #38 extension covers its H29a–d
fault composition claims using archived algebra and explicit NOT_CHECKABLE disclosures.
It neither reruns the database/witness nor turns an audit PASS into new evidence.

## Denominators and integrity

#22 excludes `event == "reuse"` from its scope denominator, leaving 28 scope events per method.
#23 reports `baseline` plus `in_scope`, excluding `out_of_scope`.
#24 keeps `category × path` strata separate: visible 40, delayed 8, negative 16, and out-of-scope 8.
#25 keeps H1 S01–S10 separate from H2 S11 and X01–X06.
H1 is 24 invalid plus 16 valid rows per path; H2 is 12 invalid plus 16 valid rows per path.

The original four expected archives contain 160, 360, 360, and 408 rows.
The #30 pin-authority archive contains 400 rows with exactly 44 fields and a unique `case_id`.
Its fixed `benchmark/pin-authority-results.jsonl` SHA-256 is `0352b5bf787de635198688b29e603e39ef435acb0502b9c6891dd71c0ce3e731` (400 rows, 404,324 bytes).
The CLI additionally verifies their exact bytes and SHA-256 digests.
The pure `audit_archives` kernel accepts in-memory row sequences, so mutations never touch those files.

The #28 consume-revalidation archive contains 60 rows (5 paths × 12 scenarios),
55,197 bytes, 41 fields, and unique `case_id` values. Its fixed SHA-256 is
`1103e883e0bf7c6008cf58866f597cb49b9da7f9616cc12598a634ae7a174e89`.
The audit independently recomputes the published H1/H2 tables and path totals;
the overall stale/revocation/false-reject/revalidation-blocked totals are 19/15/4/15.

The #35 pin-revalidate archive contains 288 rows (8 paths × 12 scenarios × 3 cuts),
234,752 bytes, 39 fields, and unique `case_id` values. Its fixed SHA-256 is
`05e976e9a8d7fb5fc8cda656a7312cde9d723c121b4c21bbac8f4bfcad24c5d3`.
The audit adds 33 #35 checks: six archive-integrity checks; U/effect algebra;
independent H1/H2, overall, delivered, and per-path aggregates; X01/X03–X06
branch checks; pin deferral/release costs; and distinct H27a–d assertions.
Five boundaries are honestly `NOT_CHECKABLE`: DB/witness independence,
transaction domain, model scope, schedule-derived diagnostics, and the hard
production boundary described by `research/pin-revalidate.md`.
The archive-wide `effect_executed=206` value is a reproducible column-sum aggregate,
not one of the plan's 12 headline whole-table cost totals; no criterion preregisters it
as a headline total.

The #38 pin-revalidate-faults archive contains 120 rows (5 paths × 8 scenarios ×
3 cuts), 110,905 bytes, exactly 44 fields per row, and SHA-256
`fafc3c62a4c01214d5a0a6226013c2c87a55ae6c13be9f035d1c32edbc4ed6e2`.
The audit checks schema, unique keys, the complete matrix, protocol line order,
whole-table and per-path aggregates, delivered counts, and per-path barrier wait/timeout
cost fields `u2_wait_steps`, `u2_timeout`, and `barrier_timeout_total`. The
`C7-38-barrier-cost` check verifies that only `pin_revalidate_u2_barrier` has per-path
totals `(2,1,3)`; its S05 barrier `after_u` cell has `delivered='A', u2_wait_steps=2,
u2_timeout=1, barrier_timeout_total=1, revalidation_blocked=0, post_u_wrong=0`.
It also checks H29a composition cleanliness,
H29b C01/C02 costs, H29c X01/X06 boundaries, and H29d aggregate consistency.
It also compares the first 39 fields of the 72 cells shared with #35 (four paths ×
six scenarios × three cuts), finding zero mismatches. The `--archives '#38'`
subset reads #35 only as alignment input and emits checks attributed solely to #38.
C01 remains a modeled crash/recovery boundary and C02 a modeled filesystem/WAL
boundary; neither is a real fault rerun. Real recovery, filesystem behavior, and
the atomic-guard counterfactual remain explicitly `NOT_CHECKABLE`.

## Mutation evidence

The unittest suite contains 95 mutations (94 in-memory archive/oracle mutations and one
documentation-total mutation), including dedicated reuse-boundary (C4),
row/unique-key integrity (C12 boundary), and aggregate-summary mutations.
They target truth, identity, atomic paths, lag, barrier summaries, timeout behavior, wait accounting,
post-U scope, release guards, payload equality, row integrity, false-reject denominators, X05 identity,
after-U causal boundaries, historical denominator mistakes, #30 schema/key/bytes/SHA and H1/H2 table drift,
and #28 count, row/key, path/witness, X01/X04/X05/X06, bytes/SHA, and published-table drift.
#35 mutations cover totals and path strata, delivered A/N, X01/X03–X06, row/key/matrix
integrity, bytes/SHA, frozen expectation-table drift, and direct single-row mutations for
`C3-35-H1-auth-separation`, `C10-35-H1-pin-cost`, and `C5-35-X06-visible-leak`.
Each mutation must make `ok=False` and must fail its designated check id.
C8 has no fabricated data mutation because it is intentionally document-only.
The suite also verifies that archive mtimes and SHA values do not change after injection.
#38 mutations cover fields/schema, row/key/order/matrix integrity, bytes/SHA,
whole-table and path totals, H29a–d costs and boundaries, delivered and post-U totals,
the C7 barrier path/S05 after-U cost and rejection of unknown paths,
and the #35 shared projection.

## Latest result and known errata

The latest local run passes with 0 FAIL, 45 NOT_CHECKABLE, and 198 PASS checks (243 total).
The `--archives '#35'` subset has 0 FAIL, 5 NOT_CHECKABLE, and 28 PASS checks (33 total).
The `--archives '#38'` subset has 0 FAIL, 8 NOT_CHECKABLE, and 22 PASS checks (30 total).
All check ids are unique. All 95 targeted mutations were detected by 100 tests; no archive or current
research-summary mismatch was found. The explicit expectations now include the per-method/path
false-reject denominators, missing, deferral, revocation, expiry, identity (including #25 X05),
lag, release, leak, starvation, hold, barrier,
post-U, queue, and correct-payload-wrong aggregates published by the research reports.

#30 adds 32 checks: six integrity checks; truth, identity, payload, and three explicit
non-checkable boundaries; H1 denominator/wrong/rejected-valid/deferred-hold/wait/leak-release;
H2 wrong/rejected-valid/leak/release/starvation/wait/timeout/post-U; complete U-point totals; and
H2a–H2e assertions. These are archive algebra only and do not rerun the experiment, DB, or witness.
The `post_u_wrong` check preserves the gated X04 definition in `research/pin-authority.md`; it does
not reinterpret the field as an ungated stale-effect count.

#28 adds 28 checks: six integrity checks; consume/effect and U-point algebra;
H1/H2 summaries, path and overall totals, U/U2 witness counts, the frozen H1
criterion, X01–X06 boundaries, wait/timeout and effect gating; plus five explicit
NOT_CHECKABLE boundaries. Witness independence and transaction-domain premises
still require a rerun. The schedule-derived `queue_bypass`,
`revocation_never_visible`, `revocation_lag_steps`, and `other_queue_converged`
fields are not treated as DB measurements. The non-exhaustive
`identity_mismatch_effect`/`expired_effect` stale decomposition remains disclosed
as in `research/consume-revalidation.md` and does not change the verdict.

#35 check ids are `S-35-{rows,schema,unique-key,matrix,bytes,sha256}`,
`C1-35-{U-point-algebra,effect-algebra,witness-independence,X04-fail-closed}`,
`C8-35-transaction-domain`, `C12-35-model-scope`, `C5-35-{derived-diagnostics,X06-auth-block,X06-visible-leak}`,
`C13-35-hard-boundary`, `E-35-{overall-totals,delivered,H1-totals,H2-totals,H1-paths}`,
`C3-35-{H1-revalidate-zero,H1-visible-wrong,H1-auth-separation}`,
`C10-35-{H1-pin-cost,X03-pin-release}`, `C9-35-{X01-window,X06-barrier-post-u}`,
`C7-35-X05-barrier`, and `H27{a,b,c,d}-35-*`. These checks are archive algebra;
they do not rerun SQLite, witness SQL, or validate schedule-derived diagnostic fields.

#38 check ids are `S-38-{rows,schema,unique-key,matrix,line-order,bytes,sha256}`,
`C1-38-{U-point-algebra,effect-algebra,witness-independence}`,
`C5-38-derived-diagnostics`, `C8-38-transaction-domain`,
`C7-38-barrier-cost`, `C9-38-post-u-boundary`, `C10-38-{H1-pin-cost,crash-recovery,filesystem-wal}`,
`C12-38-model-scope`, `C13-38-{atomic-counterfactual,hard-boundary}`,
`E-38-{overall-totals,delivered,path-totals}`, `H29a-38-composition-clean`,
`H29b-38-{C01-crash-cost,C02-release-cost}`, `H29c-38-{X01-window,X06-boundary}`,
`H29d-38-aggregate-consistency`, and `A-38-35-shared`.

`benchmark/revocation-barrier-plan.md:103` says H2 is 9 invalid plus 19 valid;
the archive and current report show the known correction, 12 invalid plus 16 valid.
An older review reported `use_atomic_barrier` as 0/27; current main and the archive show 6/27.
These are disclosed historical errata, not reasons to weaken the executable expectations.

Do not describe an audit PASS as independent DB/witness revalidation, production safety, an SLA,
or evidence about distributed consistency. The model remains single-process, deterministic integer steps,
SQLite WAL, and a shared transaction domain; `delta` and waits are neither wall-clock time nor probabilities.
