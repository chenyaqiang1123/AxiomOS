# Validity contract executable audit

## Purpose and boundary

`benchmark.validity_audit` turns the C1–C12 archive-facing checks into a read-only executable audit.
It covers the existing #22–#25 JSONL archives and does not generate samples or invoke SQLite.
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
/usr/bin/python3 -m unittest -v test_validity_audit
```

Exit status 0 means no `FAIL`; `NOT_CHECKABLE` does not fail the audit.
Status 1 means at least one executable check failed, and status 2 means an argument or file-read error.
The JSON form contains `ok`, `totals`, and the complete structured `checks` array.

## Clause matrix

| Clause | #22 | #23 | #24 | #25 | Archive boundary |
|---|---|---|---|---|---|
| C1 truth | algebra | algebra | algebra | algebra | witness connection/SQL not checkable |
| C2 identity/authority | not checkable | tuples + mismatch | tuples + mismatch | tuples + mismatch | #22 lacks grant tuple |
| C3 U-point read | result pattern | result pattern | atomic-zero pattern | H1/H2 pattern | SQL atomicity needs rerun |
| C4 composite guard | reuse boundary | result pattern | structural | X06/result pattern | monotonicity is a premise |
| C5 revocation domains | partial/not checkable | lag algebra | lag/result pattern | lag/result pattern | scheduled fields are derived |
| C6 bounded barrier | not checkable | frozen result pattern | not checkable | H1/H2 summaries | implementation needs rerun |
| C7 cost/timeout | not checkable | not checkable | not checkable | executable algebra | cost is schedule-derived |
| C8 transaction domain | not checkable | not checkable | not checkable | not checkable | physical separation unmodeled |
| C9 post-U boundary | not checkable | not checkable | not checkable | executable scope check | causal premise remains documented |
| C10 pin/release | partial | partial | executable release checks | not checkable | absent fields are never imputed |
| C11 payload | derived | executable | executable | executable | payload equality is not validity |
| C12 scope | not checkable | after-U schedule boundary | after-U schedule boundary | after-U schedule boundary | production/distributed scope remains a documentation premise |

Every result records an id, clause, archive, result, checkability, evidence, missing fields, and provenance.
`archive-algebra` identifies direct row checks.
`derived-from-schedule` identifies cost or lag values computed by the experimental schedule.
`doc-only` identifies premises that a JSONL archive cannot establish.

## Denominators and integrity

#22 excludes `event == "reuse"` from its scope denominator, leaving 28 scope events per method.
#23 reports `baseline` plus `in_scope`, excluding `out_of_scope`.
#24 keeps `category × path` strata separate: visible 40, delayed 8, negative 16, and out-of-scope 8.
#25 keeps H1 S01–S10 separate from H2 S11 and X01–X06.
H1 is 24 invalid plus 16 valid rows per path; H2 is 12 invalid plus 16 valid rows per path.

The four expected archives contain 160, 360, 360, and 408 rows.
The CLI additionally verifies their exact bytes and SHA-256 digests.
The pure `audit_archives` kernel accepts in-memory row sequences, so mutations never touch those files.

## Mutation evidence

The unittest suite contains 37 in-memory mutations, including dedicated reuse-boundary (C4),
row/unique-key integrity (C12 boundary), and aggregate-summary mutations.
They target truth, identity, atomic paths, lag, barrier summaries, timeout behavior, wait accounting,
post-U scope, release guards, payload equality, row integrity, false-reject denominators, X05 identity,
after-U causal boundaries, and historical denominator mistakes.
Each mutation must make `ok=False` and must fail its designated check id.
C8 has no fabricated data mutation because it is intentionally document-only.
The suite also verifies that archive mtimes and SHA values do not change after injection.

## Latest result and known errata

The latest local run passes with 0 FAIL, 24 NOT_CHECKABLE, and 96 PASS checks (120 total).
All check ids are unique. All 37 targeted mutations were detected; no archive or current
research-summary mismatch was found. The explicit expectations now include the per-method/path
false-reject denominators, missing, deferral, revocation, expiry, identity (including #25 X05),
lag, release, leak, starvation, hold, barrier,
post-U, queue, and correct-payload-wrong aggregates published by the research reports.

`benchmark/revocation-barrier-plan.md:103` says H2 is 9 invalid plus 19 valid;
the archive and current report show the known correction, 12 invalid plus 16 valid.
An older review reported `use_atomic_barrier` as 0/27; current main and the archive show 6/27.
These are disclosed historical errata, not reasons to weaken the executable expectations.

Do not describe an audit PASS as independent DB/witness revalidation, production safety, an SLA,
or evidence about distributed consistency. The model remains single-process, deterministic integer steps,
SQLite WAL, and a shared transaction domain; `delta` and waits are neither wall-clock time nor probabilities.
