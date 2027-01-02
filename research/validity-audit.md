# Validity contract executable audit

## Purpose and boundary

`benchmark.validity_audit` turns the C1–C17 archive-facing checks (extending C1–C16) into a read-only executable audit.
It covers the existing #22–#25 JSONL archives, consume-revalidation #28, pin-authority #30, pin-revalidate #35, pin-revalidate-faults #38, pin-revalidate-recovery #46, and pin-revalidate-recovery-faults #49 (A28); it does not generate samples or invoke SQLite.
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
python3 -m benchmark.validity_audit --archives '#46'
/usr/bin/python3 -m benchmark.validity_audit --archives '#49'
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
| C17 recovery-write faults | — | #49 H34a/d structural guards, H34b/c model hypotheses, frozen protocol and strata | non-atomic writer assumptions; real crash behavior INDETERMINATE |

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
C16 adds the #46 recovery/reclamation/reentry gate (§5.9): frozen H33a–d criteria,
base-versus-recovery attribution, and explicit real recovery and claim boundaries.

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

The #46 pin-revalidate-recovery archive contains **120×58** (5 paths × R01–R08 ×
3 cuts), **146,726 bytes**, and SHA-256
`5771354ca673fc0b4a9e964e6cc7a70febe035658b7948d1a14b53dccb2d11a8`.
It adds **28 checks = 24 PASS / 4 NOT_CHECKABLE**: seven integrity checks (rows,
schema, unique key, matrix, line order, bytes, SHA); #38 protocol-field compatibility;
whole-table and per-path totals; reentry algebra; eight per-scenario checks of all
14 recovery fields in each cell; H33a–d criteria; and no-pin attribution.
The CLI reads the two frozen plans' `fields` declarations without importing either
model. Their first 44 names/order must match the frozen #38 declaration; JSONL keys
are alphabetically serialized, so their lexical prefix is not the protocol prefix.
The pure kernel accepts `field_orders` for injection and otherwise checks the frozen
declarations; byte/SHA checks require the CLI's `sizes` metadata.

H33a covers released control, early scans/expiry, no-reaper leakage, and second-lease
reclamation. H33b covers same/new incarnation, changed anchor, and R08 authority
versus visibility. H33c freezes 360 recovery steps, 165 scans, 72 reclaimed refs,
24 final leaked refs, and the base-phase costs. H33d retains R06 identity rejects=12,
R07 stale/post-recovery-crash=15, and R08 base stale/post-U-wrong=9/3;
residual stale reentry=21. Each path pays 33 scans; no-pin has zero reclaimed/leaked
refs but nine blocked reentries. Scenario checks cannot be replaced by whole-table sums.

The four C16 `NOT_CHECKABLE` results disclose real process recovery/lease/reaper timing;
filesystem/WAL/concurrency/multi-instance/multi-host behavior; DB/witness and step-level
early-scan assertions; and production repair/safety approval/§7 coverage/C02 atomic
counterfactual. Final counts cannot establish that scan@10 did not decrement refs;
the report's step-level SQL assertion remains separate evidence. All H33 checks here
are archive criteria, not a rerun of the original full-oracle hypothesis protocol.

## Mutation evidence

The unittest suite contains 115 mutations (114 in-memory archive/oracle/protocol mutations and one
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

#46 adds 20 mutations covering missing fields, extra/missing rows, unknown paths, row and
protocol field order, bytes/SHA, expected totals/reclaimed/blocked/leaked drift,
per-path redistribution with preserved global totals, H33a–d, second crash, R08
base-stage fields, no-pin attribution, and reentry algebra. A separate subset test
verifies #46 JSON isolation and counts and the unchanged #38 30=22/8 result.

## Latest result and known errata

The latest local run passes with 0 FAIL, 54 NOT_CHECKABLE, and 249 PASS checks (303 total).
Before A30/#49, the historical baseline was 0 FAIL, 49 NOT_CHECKABLE, and 222 PASS checks (271 total).
The `--archives '#35'` subset has 0 FAIL, 5 NOT_CHECKABLE, and 28 PASS checks (33 total).
The `--archives '#38'` subset has 0 FAIL, 8 NOT_CHECKABLE, and 22 PASS checks (30 total).
The `--archives '#46'` subset has 0 FAIL, 4 NOT_CHECKABLE, and 24 PASS checks (28 total).
All check ids are unique. All 115 targeted mutations were detected by 121 tests; no archive or current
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

#46 check ids are `S-46-{rows,schema,unique-key,matrix,line-order,bytes,sha256}`,
`A-46-38-fields`, `E-46-{overall-totals,path-totals}`,
`C16-46-{reentry-algebra,R01-cells,R02-cells,R03-cells,R04-cells,R05-cells,R06-cells,R07-cells,R08-cells,no-pin-attribution}`,
`H33a-46-reclamation`, `H33b-46-reentry`, `H33c-46-cost`, `H33d-46-hard-boundaries`,
and `C16-46-{real-recovery,filesystem-concurrency,witness-timing,claim-boundary}`.

`benchmark/revocation-barrier-plan.md:103` says H2 is 9 invalid plus 19 valid;
the archive and current report show the known correction, 12 invalid plus 16 valid.
An older review reported `use_atomic_barrier` as 0/27; current main and the archive show 6/27.
These are disclosed historical errata, not reasons to weaken the executable expectations.

Do not describe an audit PASS as independent DB/witness revalidation, production safety, an SLA,
or evidence about distributed consistency. The model remains single-process, deterministic integer steps,
SQLite WAL, and a shared transaction domain; `delta` and waits are neither wall-clock time nor probabilities.


## A28（PR #49） recovery-write faults (C17)

The [A28 report](pin-revalidate-recovery-faults.md) and [frozen plan](../benchmark/pin-revalidate-recovery-faults-plan.md)
add **32 checks = 27 PASS / 5 NOT_CHECKABLE**. The archive is **90×69 / 130,899 B**,
SHA-256 `11c2debae4441fe2d76f99fb79e5bd3f22fa712afbda132efd0d2bbe279f2f70`.
The #38 subset remains **30 = 22 PASS / 8 NOT_CHECKABLE**; #46 remains **28 = 24 PASS / 4 NOT_CHECKABLE**.

| Check group | Evidence checked |
| --- | --- |
| `S-49-{rows,schema,unique-key,bytes,sha256,matrix-order}` | 90 unique cases, 69 fields, exact bytes/SHA, ordered paths×W01–W06×cuts, H1/H2 layers |
| `A-49-compatible-fields` | protocol field order; first 58 match #46, first 44 match #38 (JSONL keys are sorted) |
| `S-49-raw-expectations` | all 90×69 cells and JSON types match plan `EXPECTATIONS_JSON` |
| `S-49-{expectations-sha256,config-sha256,protected-sha256}` | design-v2 frozen expectation bytes/hash, independently hashed plan configuration and declared SHA, exact six protected #46 file hashes |
| `H34-49-classification` | H34a/d structural invariants/regression guards; H34b/c empirically falsifiable within the model |
| `E-49-{overall-totals,scenario-totals,path-totals,fault-points,delivered,costs}` | frozen 15-column totals, six scenario strata, five path strata, fault distribution, 90/90 A/effect, lease/scan/reentry costs |
| `H34a-49-guard`, `H34d-49-{observation-units,no-pin-inert}` | correctness/W01 controls; 30 behavioral signatures, 54 deduplicated rows, 30 behavioral units × 3 cuts; no_pin inert except W02 pre_log |
| `H34b-49-log-accounting`, `H34bc-49-W02-cells` through `H34bc-49-W06-cells` | gap/fault bookkeeping invariant; log-only loss, partial reclaim, retry completion with retained traces, empty reclaim, untracked ref and blocked reentry |

`EXPECTATIONS_SHA256=1703fbac9d6e517fa7de15f3b62fd9f63e284f0700df812420ee41ff8279143e`:
the plan block was compared byte-for-byte with design v2; that pinned digest makes the audit portable without the external design file.
`CONFIG_SHA256=44c8c967f2ccc4e396d45c68bff794a9b9a8b38685e1d29f6d0b362c696e4636`:
this check hashes `CONFIGURATION_JSON`, not runtime implementation constants. No model is imported or executed.
The pure `audit_archives()` kernel accepts `protocol49=load_protocol49()`; omitted protocol evidence makes its five protocol checks NOT_CHECKABLE.
CLI runs always load this evidence. Existing subsets do not acquire #49 checks or require its protocol.

Totals include `write_faults=63, recovery_log_rows=267, recovery_log_gaps=63, refs_reclaimed=84, refs_leaked_after_recovery=24`,
`recovery_anomalies=135, reentry_blocked=12, reentry_ok=78, post_recovery_crash=30`.
The full 15-column scenario/path table is in [C17](validity-contract.md#c17-pin-revalidate-recovery-faults-恢复期写入故障边界must-not-声称).
`fault_point` is pre_log 15 / mid_scan 24 / mid_release 12 / mid_lease 12 / empty 27.
The 90 rows are not 90 independent observations. Log gaps equal write faults by bookkeeping convention, not independent empirical evidence.

The five honest NOT_CHECKABLE checks are:

- `C17-49-real-faults`: real process crash, filesystem tear, WAL recovery and fsync timing.
- `C17-49-concurrency`: concurrency, multiple instances and multiple hosts.
- `C17-49-non-atomic-model`: mid_release inherits the transaction boundary; pre_log/mid_scan/mid_lease are hypothetical non-atomic writers. **非原子恢复写者假设，非 SQLite 事务语义；真实单事务崩溃整体回滚 → 真实系统 INDETERMINATE**. Scripted crashes are state transitions, not process termination, including mid_release.
- `C17-49-claim-boundary`: no production repair, safety approval or §7 coverage; X01/X03/X06/C01/C02 remain.
- `C17-49-guard-support`: H34a/d guard passes do not establish empirical hypothesis support or independent model replay.

A30 appends **32 mutation tests (m115–m146)** and three baseline/documentation tests, preserving the previous 121 tests (**156 total**).
Mutations target every new PASS check, including protocol values/types, declarations, configuration, protected paths/hashes,
stratum redistribution with unchanged totals, classification, deduplication and compatibility order.


Regression history and resolution: after R32 A30 began, A28's `OTHER_PROTECTED_SHA256`
was found to freeze four validity files (`benchmark/validity_audit.py`,
`research/validity-audit.md`, `research/validity-contract.md`, and `test_validity_audit.py`),
causing 3 failures and 7 errors in the A28 suite. A28 plan v1.1 (R32) removed those four
files from that list, retaining its other 7 entries and all six frozen #46
`PROTECTED_SHA256` files, and recomputed `CONFIG_SHA256` as
`44c8c967f2ccc4e396d45c68bff794a9b9a8b38685e1d29f6d0b362c696e4636`.
The combined tree now passes all **230 tests**: `test_pin_revalidate_recovery_faults`
**39 tests OK**, `test_pin_revalidate_recovery` 18, `test_pin_revalidate_faults` 17,
and `test_validity_audit` 156, all OK. `benchmark.validity_audit` remains
**303 = 249 PASS / 54 NOT_CHECKABLE**, with 0 FAIL; #49 is 32 = 27/5,
#38 is 30 = 22/8, and #46 is 28 = 24/4 (PASS/NOT_CHECKABLE).
The A28 archive SHA `11c2debae4441fe2d76f99fb79e5bd3f22fa712afbda132efd0d2bbe279f2f70`
and `EXPECTATIONS_SHA256=1703fbac9d6e517fa7de15f3b62fd9f63e284f0700df812420ee41ff8279143e`
are unchanged, as are `EXPECTATIONS_JSON`, signatures, the matrix and H34 semantics.
For these four validity files, A28（PR #49） plan v1.1 supersedes the enumeration in design v2 §8: this controlled supersession（受控取代）follows design v2 §7, which deferred audit/contract C17 coverage to later rounds. The remaining seven §8 entries and all six #46 `PROTECTED_SHA256` files remain frozen. The revision also added the exact-membership metadata test `test_other_protected_scope_v1_1` (38 → 39 tests) and rewrote the configuration explanation.

Audit-chain anchoring（审计链锚定）for A28（PR #49）rests on the archive (90×69 / 130,899 B / SHA `11c2deba…`), `EXPECTATIONS_SHA256=1703fbac…`, plan v1.1 `CONFIG_SHA256=44c8c967…` (full digests above), and the six #46 `PROTECTED_SHA256` files. The four governance files removed from A28 `OTHER_PROTECTED_SHA256` are maintained through validity-audit’s own tests and contract review. A30 added **32 = 27 PASS / 5 NOT_CHECKABLE** checks for A28（PR #49）; the full audit is **303 = 249 PASS / 54 NOT_CHECKABLE / 0 FAIL**.
This protection-scope revision supplies no new production or real-system evidence.
