# Pin-scope: conditional release and negative cases

## Result

The deterministic 360-row run supports the safety portion of H1 but is a
**counterexample to H1 as fully preregistered**, and is a **counterexample to
H2**.  The archive is 291,967 bytes with SHA-256
`1050d4751161df2089cede8a6c5c34e545b40ba251f8ed2ae01c3234a4d9cb54`.

| category | path | rows | wrong | rejected valid | rows leaking refs | release rejected | starvation steps |
|---|---|---:|---:|---:|---:|---:|---:|
| in_scope_visible | pin_auto | 40 | 11 | 0 | 0 | 0 | 0 |
| in_scope_visible | pin_cond_release | 40 | 11 | 0 | 0 | 0 | 0 |
| in_scope_visible | pin_atomic_use | 40 | 0 | 0 | 0 | 0 | 0 |
| in_scope_visible | pin_atomic_cond | 40 | 0 | 0 | 0 | 0 | 0 |
| in_scope_visible | use_atomic | 40 | 0 | 0 | 0 | 0 | 0 |
| in_scope_delayed | each path | 8 | 6 | 0 | 0 | 0 | 0 |
| negative | pin_auto | 16 | 7 | 0 | 10 | 0 | 12 |
| negative | pin_cond_release | 16 | 7 | 0 | 13 | 3 | 12 |
| negative | pin_atomic_use | 16 | 0 | 0 | 10 | 0 | 12 |
| negative | pin_atomic_cond | 16 | 0 | 0 | 13 | 3 | 12 |
| negative | use_atomic | 16 | 0 | 0 | 0 | 0 | 0 |
| out_of_scope | pin_auto / pin_cond_release | 8 each | 2 each | 0 | 0 | 0 | 0 |
| out_of_scope | each atomic path | 8 each | 0 | 0 | 0 | 0 | 0 |

H1's primary safety observations hold: atomic conditional pin and unpinned
atomic use have no wrong delivery, valid rejection, or leak in the 40 scoped
rows, and release-only and automatic pin have equal wrong counts.  However,
the frozen H1 item 3 predicts eight pin-auto wrong rows and the measured count
is 11.  With the four cuts, invalid authorization is already present at
`before_v` and produces no delivery, while S06/S07/S10/S11/S12 produce the
measured schedule-specific set.  Because all preregistered clauses are
conjunctive, H1 is recorded as a counterexample, not silently weakened.

H2a holds exactly: all five paths are wrong for S08/S09 at the three pre-U
cuts, visibility is still zero at U, and propagation converges after release
with measured lag 1 or 2.  N01 also exhibits the intended automatic
cross-incarnation decrement and conditional rejection/leak at `after_v` and
`after_r`.

H2b and H2c do not hold in full.  N03 is specified as `crash_never_release`; therefore
it cannot simultaneously perform the automatic or conditional release that
H2b requires.  Its measured cross-incarnation and release-rejection flags are
both zero.  N04 has no identity writer, so its requested four writer-starvation
steps are zero (N02 measures four).  Finally, X02 has wrong rows in both
unguarded paths, but X01 has none: its pre-validation reservation fails and its
post-reservation cooperative write is deferred; atomic paths reject both
invalid premises.  Thus H2c's requirement that each premise failure produce a
wrong row is not met.  These protocol-level counterexamples are retained
without changing scenarios or criteria.

## Reproduction and boundary

```sh
work=$(mktemp -d)
python3 -m benchmark.pin_scope_capture "$work/rows"
cmp "$work/rows" benchmark/pin-scope-results.jsonl
/usr/bin/python3 -m unittest -v test_pin_scope
python3 -m unittest discover -v
```

This verifies deterministic single-process logical schedules on the current
macOS host.  It does not verify real threads/processes, actual crash recovery,
wall-clock waiting, starvation probability, performance, production safety,
or Linux architecture portability.  Wrong delivery denotes current-validity
failure and is not a content-corruption rate.
