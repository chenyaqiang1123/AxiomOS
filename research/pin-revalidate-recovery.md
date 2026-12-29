# Pin-revalidate recovery, lease reclamation, and reentry boundaries

## Decision

H33a **SUPPORTED**, H33b **SUPPORTED**, H33c **SUPPORTED**, H33d **SUPPORTED** within the frozen deterministic model. All **120 单元 × 58 fields** match the accepted [EXPECTATIONS_JSON](../benchmark/pin-revalidate-recovery-plan.md), including types and matrix order. Two independent SQLite runs and the capture replay have identical signatures. No expectation or matrix changes were made.

The three-state rule is shared by H33a–d: any frozen value mismatch gives **COUNTEREXAMPLE**; missing/unparseable evidence, incomplete replay, wrong shape, script/constant drift, or archive SHA mismatch gives **INDETERMINATE**; complete matching evidence gives **SUPPORTED**. A detected value counterexample takes precedence over missing evidence. Before initial capture, the missing archive is permitted only for publication after all other protocol checks pass; it does not itself produce a supported decision.

## Totals and attribution

| Field | Total across 120 units |
| --- | ---: |
| lease_expired | 84 |
| recovery_steps | 360 |
| reaper_scans | 165 |
| reaper_early_scans | 36 |
| reclaim_rejected_identity | 12 |
| refs_reclaimed | 72 |
| refs_leaked_after_recovery | 24 |
| reentry_attempts | 75 |
| reentry_blocked | 39 |
| reentry_ok | 36 |
| reentry_stale | 21 |
| incarnation_reused | 15 |
| post_recovery_crash | 15 |
| post_release_crash | 15 |
| refs_leak (before recovery) | 84 |
| unreleased_on_crash (before recovery) | 84 |
| false_reject (before recovery) | 9 |
| revalidation_blocked (before recovery) | 15 |

Each path has 24 units and pays 33 scans. Stale reentries are a subset of successful reentries, not additional attempts.

| Path | Reclaimed | Final leaked refs | Blocked | OK | Stale |
| --- | ---: | ---: | ---: | ---: | ---: |
| pin_revalidate_u2_auth | 18 | 6 | 9 | 6 | 3 |
| pin_revalidate_u2_barrier | 18 | 6 | 6 | 9 | 6 |
| pin_auth_u | 18 | 6 | 9 | 6 | 3 |
| pin_visible | 18 | 6 | 6 | 9 | 6 |
| no_pin_u2_auth | 0 | 0 | 9 | 6 | 3 |

No-pin has zero lease expiry, reclamation, and final leaked refs in every row. Its scan costs remain 33, with nine blocked reentries. This separates recovery scheduling costs from pin ownership benefits.

## Recovery and boundary results

The lease/reentry decisions follow this bounded flow:

```mermaid
flowchart TD
    A[Crash while holding refs] --> B[Scan lease]
    B -->|Before expiry| C[Keep refs]
    B -->|Expired| D{Anchor matches?}
    D -->|Yes| E[Reclaim refs]
    D -->|No: R06| F[Reject reclamation; keep refs]
    A --> G[Recover event]
    G --> H{Incarnation}
    H -->|Same: R04| I[Block reentry]
    H -->|New| J[Acquire fresh lease and apply U/U2]
    J --> K[Effect witness; release or scripted crash]
```

**R01/R02/R03 — release versus crash-hold.** R01 releases before its scan and subsequent crash: 15 scans, no reclaim or leak, 15 post-release crashes. It executes two script operations per unit. R02 scans at 10 before lease expiry at 12, recovers at 13, and reclaims at 14: four pin paths contribute 12 early scans and 12 reclaimed refs; no leak remains. R03 recovers at 13 but never scans: 12 pin refs remain leaked despite expiry. Thus recovery alone does not reclaim refs. A direct SQL test checks that scan@10 retains the ref and scan@12 reclaims it.

**R04/R05 — reentry identity.** All 15 same-incarnation attempts in R04 are blocked, followed by reclamation of 12 original pin refs. R05 reclaims 12 refs and permits all 15 new-incarnation attempts after recovery. Fresh pin leases are acquired before fresh U/U2 checks, then released on ordinary completion.

**R06 — changed anchor.** The base U-after event changes (instance,generation) from (1,7) to (2,8). The reaper rejects 12 pin reclamations instead of decrementing the new incarnation's refs; those 12 refs remain leaked. All 15 reentries are blocked, including no-pin via its fresh identity read. This X03 boundary is preserved.

**R07 — second crash and TOCTOU.** All 15 new reentries pass their checks, then encounter cooperative revocation after U2 and before the effect witness: 15 stale reentries and 15 post-recovery crashes. The second pin lease starts at 16 and expires at 28; scan@26 is early, scan@30 reclaims it. Across pin paths, original and second leases contribute 24 reclaimed refs, 12 early scans, and zero final leak; all paths together pay 45 scans. The X01 check/effect gap survives recovery.

**R08 — invisible uncooperative revocation.** Base-stage totals are consumed_stale=9, post_u_wrong=3, queue_bypass=15, and revalidation_blocked=6. On reentry, auth paths block nine attempts; barrier and visible paths allow six stale effects because the uncooperative revocation never enters the visible queue. This X06 boundary survives both fresh lease acquisition and recovery.

Reclamation by scenario is R02/R04/R05/R07/R08 = 12/12/12/24/12, totaling 72. Residual leakage is R03 12 + R06 12 = 24. Stale reentry is R07 15 + R08 6 = 21.

## Compatibility and interpretation

The implementation is an independent copy of #38's SQLite model, reviewed against the design prototype; it imports no upstream benchmark. The first 44 field names, order, and meanings remain those of #38. `refs_leak` and `unreleased_on_crash` describe the base phase and are not rewritten after recovery. New fields occupy positions 45–58.

| Existing boundary | Recovery mapping |
| --- | --- |
| Normal pin release | R01 control |
| C01 crash-held refs | R02/R03/R04/R05 recovery variants |
| X03 identity rebind | R06 anchored rebind and rejected reclamation |
| X01 post-U2 revocation | R07 reentry effect gap |
| X06 queue bypass | R08 base and reentry stale effects |
| C02 slot-only release | No new slot-only treatment or elimination claim |

`GRANT_LEASE_UNTIL=40` extends the original grant horizon to cover reentry; base-stage times remain below the old horizon. Pin TTL=12, origin=0, reentry U2 delay=2, effect delay=3, and K_BARRIER=2 are frozen model constants.

Interpretation notes: R01's two operations imply recovery_steps=2. The design closing phrase “无回收者泄漏留 24” combines R03's 12 unscanned refs with R06's 12 identity-rejected refs; only R03 has no reaper. Barrier after_u retains #38's t_u=1. Recovery is a session-level event even if its original lease was already reclaimed; lease recovered flags update remaining held/crashed leases. Identity-rejected lease state is terminal in this bounded script, which has no repeat rejected scan. The JSON is authoritative for all 120 rows.

## Evidence and verification

Archive: [pin-revalidate-recovery-results.jsonl](../benchmark/pin-revalidate-recovery-results.jsonl), **120 lines**, **146,726 bytes**, each with 58 fields.

**SHA-256:** `5771354ca673fc0b4a9e964e6cc7a70febe035658b7948d1a14b53dccb2d11a8`.

This is the SHA of the actual captured archive. It equals the prototype signature because both use `json.dumps(row, sort_keys=True, separators=(",", ":"))` plus one newline per row. Model dictionary insertion order separately matches the plan's field order. Capture validates the bounded rows and frozen protocol before fsync and atomic os.replace, refuses an existing target, and removes temporary files on failure. This is a single-publisher capture contract; concurrent publication is outside the model.

Validation: recovery suite **18 tests OK**; unchanged #38 suite **17 tests OK**; unchanged validity-audit suite **100 tests OK**. The R26 probe returns `AXIOM_R26_RECOVERY_OK`. Capture replay with `--out` is byte-identical under `cmp`. The only changed tracked file is research/README.md (+1 index line); six new files complete the seven-file scope.

Mutation checks execute changed implementation code, not merely changed output rows:

| Mutation | Observed failing check |
| --- | --- |
| Skip ref decrement | Frozen oracle mismatch / COUNTEREXAMPLE |
| Reclaim before expiry | Direct SQL boundary assertion fails at step 10 |
| Never treat lease as expired | Frozen oracle mismatch / COUNTEREXAMPLE |
| Accept same incarnation | Frozen oracle mismatch / COUNTEREXAMPLE |
| Recover does not enable reentry | Frozen oracle mismatch / COUNTEREXAMPLE |
| Alter R02/R06/R08 plan values (three separate mutations) | Independent oracle mismatch / COUNTEREXAMPLE |

Early reclamation can preserve final counts, including the early-scan count, so the step-level assertion is necessary in addition to the 120×58 oracle. Capture tests cover success, duplicate refusal, 119/121 rows, generator failure, byte overflow, fsync failure, and replace failure without residual files. Protocol tests exercise SUPPORTED, COUNTEREXAMPLE, and INDETERMINATE, including missing evidence, drift, and replay mismatch.

Reproduce from the repository root; the original archive already exists and is intentionally not overwritten:

```sh
/usr/bin/python3 -m benchmark.pin_revalidate_recovery
/usr/bin/python3 -m unittest -v test_pin_revalidate_recovery
/usr/bin/python3 -m unittest -v test_pin_revalidate_faults
/usr/bin/python3 -m unittest -v test_validity_audit
/usr/bin/python3 /Users/jason.chen/.dsh/bot/workspace/agent-leader/checks/axiom_r26_probe.py
replay_dir=$(mktemp -d)
/usr/bin/python3 -m benchmark.pin_revalidate_recovery_capture --out "$replay_dir/results.jsonl"
cmp benchmark/pin-revalidate-recovery-results.jsonl "$replay_dir/results.jsonl"
shasum -a 256 benchmark/pin-revalidate-recovery-results.jsonl
```

Initial publication used `/usr/bin/python3 -m benchmark.pin_revalidate_recovery_capture benchmark/pin-revalidate-recovery-results.jsonl` after freezing the plan and checking all expectations on two runs.

## Model limits / 禁止外推

This is deterministic, single-process, integer-step execution using real SQLite tables, three connections, transactions, and WAL. Scripted crashes are state transitions, not process termination. No sleep, RNG, threads, subprocesses, network, or wall-clock lease timing drive the model. Counts are logical operations, not latency, throughput, probability, or real recovery time.

Real crash recovery, real lease/reaper behavior, filesystem tears, WAL recovery, concurrent or multi-instance/multi-host operation, and the C02 atomic-guard counterfactual remain **INDETERMINATE**. This is not a production repair or safety approval and does not establish §7 coverage. X01/X03/X06 and C01/C02 boundaries are not eliminated. Existing #22–#38 archives, research conclusions, validity-contract/C15, validity-audit, and implementation files remain unchanged; C16 remains deferred.
