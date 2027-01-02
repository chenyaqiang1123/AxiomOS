"""A28 independent oracle, SQL boundaries, executable mutations and publication."""
from contextlib import ExitStack, contextmanager
import copy
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile
import types
import unittest
from unittest.mock import patch

from benchmark import pin_revalidate_recovery_faults as model
from benchmark import pin_revalidate_recovery_faults_capture as capture

ROOT = Path(__file__).resolve().parent
PLAN = ROOT / 'benchmark/pin-revalidate-recovery-faults-plan.md'
ARCHIVE = ROOT / 'benchmark/pin-revalidate-recovery-faults-results.jsonl'
PATHS = ['pin_revalidate_u2_auth', 'pin_revalidate_u2_barrier',
         'pin_auth_u', 'pin_visible', 'no_pin_u2_auth']
SCENARIOS = ['W01', 'W02', 'W03', 'W04', 'W05', 'W06']
CUTS = ['before_v', 'after_v', 'after_u']
ARCHIVE_SHA = '11c2debae4441fe2d76f99fb79e5bd3f22fa712afbda132efd0d2bbe279f2f70'
EXPECTATIONS_SHA = '1703fbac9d6e517fa7de15f3b62fd9f63e284f0700df812420ee41ff8279143e'


def oracle(path=PLAN):
    # Independent of the implementation parser and configuration.
    blocks = re.findall(r'```json\n(.*?)\n```', path.read_text(), re.S)
    return next(json.loads(block) for block in blocks
                if isinstance(json.loads(block), dict) and
                json.loads(block).get('schema') ==
                'axiom.pin-revalidate-recovery-faults.expectations.v1')


def oracle_decision(rows, expected):
    if len(rows) != 90 or any(list(row) != expected['fields'] for row in rows):
        return 'INDETERMINATE'
    for row, unit in zip(rows, expected['units']):
        for key, value in zip(expected['fields'], unit):
            if type(row[key]) is not type(value) or row[key] != value:
                return 'COUNTEREXAMPLE'
    return 'SUPPORTED'


def mutant(*replacements):
    source = Path(model.__file__).read_text()
    for old, new in replacements:
        if source.count(old) != 1:
            raise AssertionError('mutation must hit one implementation site: ' + old)
        source = source.replace(old, new)
    module = types.ModuleType('a28_mutant')
    module.__file__ = model.__file__
    exec(compile(source, model.__file__, 'exec'), module.__dict__)
    return module


@contextmanager
def database(module=model):
    with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
        yield module.setup(stack, Path(tmp) / 'boundary.sqlite')


def state():
    result = dict.fromkeys(('recovery_steps reaper_scans reaper_early_scans '
        'reclaim_rejected_identity refs_reclaimed reentry_attempts reentry_blocked '
        'reentry_ok reentry_stale incarnation_reused post_recovery_crash '
        'post_release_crash reentry_lease_acquired write_faults recovery_log_gaps '
        'reclaim_partial reclaim_empty stale_lease_reclaims untracked_refs '
        'post_fault_scans').split(), 0)
    result.update(recovered=True, fault_seen=False, fault_point='', torn_sessions=set())
    return result


class RecoveryFaultTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = list(model.run_matrix())
        cls.expected = oracle()

    def assert_status(self, result, status):
        self.assertEqual(result['decisions'], dict.fromkeys(
            ('H34a', 'H34b', 'H34c', 'H34d'), status), result)

    def assert_oracle(self, rows, expected=None):
        self.assertEqual(oracle_decision(rows, self.expected if expected is None else expected),
                         'SUPPORTED')

    def test_frozen_json_types_shape_order(self):
        self.assertEqual(model.object_signature(self.expected), EXPECTATIONS_SHA)
        self.assertEqual(len(self.rows), 90)
        self.assertEqual(len(self.expected['fields']), 69)
        self.assertEqual([r['case_id'] for r in self.rows],
                         ['%s:%s:%s' % (s, p, c) for p in PATHS for s in SCENARIOS for c in CUTS])
        self.assertEqual(self.expected['paths'], PATHS)
        self.assertEqual(self.expected['scenarios'], SCENARIOS)
        self.assertEqual(self.expected['cuts'], CUTS)
        self.assert_oracle(self.rows)
        self.assertEqual([json.loads(line) for line in ARCHIVE.read_bytes().splitlines()], self.rows)

    def test_two_runs_archive_bytes_and_signature(self):
        second = list(model.run_matrix())
        raw = model.encoded_rows(self.rows)
        self.assertEqual(raw, model.encoded_rows(second))
        self.assertEqual(raw, ARCHIVE.read_bytes())
        self.assertEqual(len(raw), 130899)
        self.assertEqual(raw.count(b'\n'), 90)
        self.assertEqual(hashlib.sha256(raw).hexdigest(), ARCHIVE_SHA)

    def test_cli_and_two_captures_cmp(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            for i in range(2):
                out = tmp / str(i)
                result = subprocess.run(['/usr/bin/python3', '-m',
                    'benchmark.pin_revalidate_recovery_faults', '--out', str(out)],
                    cwd=ROOT, check=True, capture_output=True, text=True)
                self.assertIn('ROWS 90\nFIELDS 69\nBYTES 130899', result.stdout)
                self.assertIn(ARCHIVE_SHA, result.stdout)
                self.assertIn('H34d SUPPORTED', result.stdout)
                target = tmp / ('capture%d.jsonl' % i)
                subprocess.run(['/usr/bin/python3', '-m',
                    'benchmark.pin_revalidate_recovery_faults_capture', '--out', str(target)],
                    cwd=ROOT, check=True, capture_output=True)
                for file in (out / 'raw.jsonl', target):
                    subprocess.run(['cmp', str(ARCHIVE), str(file)], check=True)

    def test_sql_partial_retry_torn_and_untracked(self):
        for path in PATHS[:-1]:
            for sid, refs, lease in [('W03', 1, 'crashed'), ('W04', 0, 'reclaimed'),
                                     ('W05', 0, 'reclaimed'), ('W06', 1, None)]:
                with self.subTest(path=path, scenario=sid), database() as cs:
                    row = model.trial(*cs, path, sid, model.WSCEN[sid], 'before_v')
                    r, w, x = cs
                    self.assertEqual(x.execute('SELECT refs FROM slots WHERE slot=1').fetchone(), (refs,))
                    self.assertEqual(x.execute("SELECT state FROM pin_leases WHERE session='R2'").fetchone(),
                                     None if lease is None else (lease,))
                    self.assertEqual(x.execute('SELECT COUNT(*) FROM recovery_log').fetchone()[0],
                                     row['recovery_log_rows'])
                    if sid == 'W05':
                        self.assertEqual(row['reclaim_empty'], 1)
                    self.assertEqual(x.execute('PRAGMA query_only').fetchone(), (1,))
                    self.assertEqual(w.execute('PRAGMA journal_mode').fetchone(), ('wal',))
                    self.assertFalse(r.in_transaction or w.in_transaction or x.in_transaction)

    def test_sql_no_pin_injection_is_inert(self):
        clean = copy.deepcopy(model.WSCRIPTS)
        for sid in SCENARIOS:
            clean[sid] = tuple((kind, step, None if kind == 'scan' else
                {k: v for k, v in param.items() if k not in ('fault', 'torn_release')}
                if isinstance(param, dict) else param) for kind, step, param in clean[sid])
        for sid in SCENARIOS[2:]:
            with self.subTest(sid=sid), database() as cs:
                faulted = model.trial(*cs, PATHS[-1], sid, model.WSCEN[sid], CUTS[0])
                logs = cs[2].execute('SELECT * FROM recovery_log ORDER BY rowid').fetchall()
                self.assertEqual(cs[2].execute('SELECT COUNT(*) FROM pin_leases').fetchone(), (0,))
                with patch.object(model, 'WSCRIPTS', clean):
                    normal = model.trial(*cs, PATHS[-1], sid, model.WSCEN[sid], CUTS[0])
                self.assertEqual(faulted, normal)
                self.assertEqual(cs[2].execute('SELECT * FROM recovery_log ORDER BY rowid').fetchall(), logs)

    def test_sql_w06_scans_cannot_reclaim_but_new_reentry_can_succeed(self):
        with database() as cs:
            model.trial(*cs, PATHS[0], 'W06', model.WSCEN['W06'], CUTS[0])
            r, w, x = cs
            st = state()
            for step in (20, 24, 30):
                model.reaper_scan(w, step, st)
                self.assertEqual(x.execute('SELECT refs FROM slots WHERE slot=1').fetchone(), (1,))
            model.reentry_attempt(r, w, x, PATHS[0], 32, 'new', {}, st)
            self.assertEqual(st['reentry_ok'], 1)
            self.assertEqual(x.execute('SELECT refs FROM slots WHERE slot=1').fetchone(), (1,))
            self.assertEqual(x.execute("SELECT state FROM pin_leases WHERE session='R2'").fetchone(), ('released',))

    def test_sql_scan_expiry_and_session_order(self):
        with database() as cs:
            r, w, x = cs
            model.reset(w, 'W03')
            w.execute('UPDATE slots SET refs=2 WHERE slot=1')
            # Reverse insertion order must not reverse reclamation order.
            w.execute("INSERT INTO pin_leases VALUES('R2',1,1,7,12,'crashed',1)")
            w.execute("INSERT INTO pin_leases VALUES('R1',1,1,7,12,'crashed',1)")
            st = state()
            model.reaper_scan(w, 11, st, 'mid_scan')
            self.assertEqual(st['write_faults'], 0)
            self.assertEqual(x.execute('SELECT refs FROM slots WHERE slot=1').fetchone(), (2,))
            model.reaper_scan(w, 12, st, 'mid_scan')
            self.assertEqual(x.execute('SELECT session,state FROM pin_leases ORDER BY session').fetchall(),
                             [('R1', 'reclaimed'), ('R2', 'crashed')])
            self.assertEqual(st['reclaim_partial'], 1)

    def test_sql_pre_log_keeps_state_without_log(self):
        with database() as cs:
            r, w, x = cs
            model.reset(w, 'W02')
            w.execute('UPDATE slots SET refs=1 WHERE slot=1')
            w.execute("INSERT INTO pin_leases VALUES('R1',1,1,7,12,'crashed',1)")
            st = state()
            self.assertEqual(model.reaper_scan(w, 14, st, 'pre_log'), 'crashed')
            self.assertEqual(x.execute('SELECT refs FROM slots WHERE slot=1').fetchone(), (0,))
            self.assertEqual(x.execute('SELECT state FROM pin_leases').fetchone(), ('reclaimed',))
            self.assertEqual(x.execute('SELECT COUNT(*) FROM recovery_log').fetchone(), (0,))

    def assert_cut_invariance(self, rows):
        ignore = {'case_id', 'cut', 't_u', 't_u2_actual', 't_effect'}
        for path in PATHS:
            for sid in SCENARIOS:
                values = [{k: v for k, v in r.items() if k not in ignore}
                          for r in rows if r['path'] == path and r['scenario'] == sid]
                self.assertEqual(len(values), 3)
                self.assertEqual(len(values[0]), 64)
                self.assertEqual(values[0], values[1])
                self.assertEqual(values[0], values[2])

    def assert_no_pin_inert(self, rows):
        for row in rows:
            if row['path'] == PATHS[-1] and row['scenario'] != 'W02':
                self.assertEqual(row['write_faults'], 0)
                self.assertEqual(row['fault_point'], '')
                self.assertEqual(row['recovery_anomalies'], 0)
                self.assertEqual(row['reentry_ok'], 1)

    def test_structural_cut_invariance_and_observation_units(self):
        self.assert_cut_invariance(self.rows)
        for ignored, count in [({'case_id', 'cut'}, 54),
                ({'case_id', 'cut', 't_u', 't_u2_actual', 't_effect'}, 30)]:
            signatures = {json.dumps({k: v for k, v in r.items() if k not in ignored}, sort_keys=True)
                          for r in self.rows}
            self.assertEqual(len(signatures), count)

    def test_structural_no_pin_and_accounting_identity(self):
        self.assert_no_pin_inert(self.rows)
        for row in self.rows:
            self.assertEqual(row['recovery_log_gaps'], row['write_faults'])
            self.assertEqual(row['recovery_anomalies'], sum(row[k] for k in
                ('recovery_log_gaps', 'reclaim_partial', 'reclaim_empty',
                 'stale_lease_reclaims', 'untracked_refs')) + abs(row['lease_ref_mismatch']))
        self.assertEqual(sum(r['u2_attempts'] for r in self.rows), 54)

    def test_totals_scenarios_and_path_symmetry(self):
        fields = ('write_faults recovery_log_rows recovery_log_gaps refs_reclaimed '
                  'refs_leaked_after_recovery reclaim_partial reclaim_empty stale_lease_reclaims '
                  'untracked_refs lease_ref_mismatch post_fault_scans recovery_anomalies '
                  'reentry_blocked reentry_ok post_recovery_crash').split()
        values = [
            [0,60,0,12,0,0,0,0,0,0,0,0,0,15,0],
            [15,45,15,12,0,0,0,0,0,0,0,15,0,15,0],
            [12,33,12,12,12,12,0,0,0,0,0,24,0,15,15],
            [12,48,12,24,0,12,0,0,0,0,12,24,0,15,15],
            [12,33,12,12,0,0,12,12,0,0,12,36,0,15,0],
            [12,48,12,12,12,0,0,0,12,12,0,36,12,3,0],
        ]
        for sid, totals in zip(SCENARIOS, values):
            self.assertEqual([sum(r[k] for r in self.rows if r['scenario'] == sid) for k in fields], totals)
        self.assertEqual([sum(r[k] for r in self.rows) for k in fields],
                         [63,267,63,84,24,24,12,12,12,12,24,135,12,78,30])
        for path in PATHS[:-1]:
            self.assertEqual([sum(r[k] for r in self.rows if r['path'] == path) for k in fields],
                             [15,51,15,21,6,6,3,3,3,3,6,33,3,15,6])
        self.assertEqual([sum(r[k] for r in self.rows if r['path'] == PATHS[-1]) for k in fields],
                         [3,63,3,0,0,0,0,0,0,0,0,3,0,18,6])

    def test_readonly_46_compatibility(self):
        old = [json.loads(line) for line in
               (ROOT / 'benchmark/pin-revalidate-recovery-results.jsonl').read_bytes().splitlines()]
        for row in self.rows:
            if row['scenario'] != 'W01':
                continue
            base = next(r for r in old if r['scenario'] == 'R02' and
                        r['path'] == row['path'] and r['cut'] == row['cut'])
            for field in self.expected['fields'][:58]:
                if field in ('case_id', 'scenario', 'layer'):
                    continue
                extra = int(field in ('recovery_steps', 'reentry_attempts', 'reentry_ok'))
                self.assertEqual(row[field], base[field] + extra if extra else base[field], field)

    def assert_mutant_rejected(self, changed):
        rows = list(changed.run_matrix())
        with self.assertRaises(AssertionError):
            self.assert_oracle(rows)
        self.assert_status(changed.protocol_check(rows), 'COUNTEREXAMPLE')
        return rows

    def test_mutation_remove_mid_scan_crash(self):
        changed = mutant(('if fault == "mid_scan" and reclaimed >= 1 and st["fault_point"] == "":',
                          'if False:'))
        rows = self.assert_mutant_rejected(changed)
        self.assertEqual(next(r for r in rows if r['scenario'] == 'W03')['refs_leaked_after_recovery'], 0)

    def test_mutation_atomic_scan_rollback(self):
        old = '''            w.commit()
            st["refs_reclaimed"] += reclaimed
            _fault(st, "mid_scan")
            st["reclaim_partial"] = 1
            st["recovery_log_gaps"] += 1
            return "crashed"'''
        changed = mutant((old, '''            w.rollback()
            _fault(st, "mid_scan")
            return "crashed"'''))
        rows = self.assert_mutant_rejected(changed)
        row = next(r for r in rows if r['scenario'] == 'W03')
        self.assertEqual([row[k] for k in ('refs_leaked_after_recovery', 'reclaim_partial', 'recovery_log_gaps')], [2,0,0])

    def test_mutation_forget_torn_session(self):
        rows = self.assert_mutant_rejected(mutant(('st["torn_sessions"].add("R2")', 'pass')))
        self.assertEqual(sum(r['stale_lease_reclaims'] for r in rows), 0)

    def test_mutation_insert_lease_before_ref(self):
        old = '''            # refs+1 committed, crash before the pin_leases row is written
            r.execute("BEGIN IMMEDIATE")'''
        new = '''            # Mutant: register the lease before incrementing refs.
            r.execute("BEGIN IMMEDIATE")
            r.execute("INSERT INTO pin_leases VALUES('R2',1,1,7,?,'crashed',1)", (step + PIN_LEASE_TTL,))'''
        changed = mutant((old, new), ('st["untracked_refs"] += 1',
            '''st["untracked_refs"] += int(r.execute("SELECT 1 FROM pin_leases WHERE session='R2'").fetchone() is None)'''))
        rows = self.assert_mutant_rejected(changed)
        self.assertEqual(sum(r['untracked_refs'] for r in rows), 0)
        self.assertEqual(sum(r['lease_ref_mismatch'] for r in rows), 0)
        with database(changed) as cs:
            changed.trial(*cs, PATHS[0], 'W06', changed.WSCEN['W06'], CUTS[0])
            self.assertEqual(cs[2].execute("SELECT state FROM pin_leases WHERE session='R2'").fetchone(), ('crashed',))

    def test_mutation_pre_log_writes_log_first(self):
        old = '    rows = [row for row in _leases(w) if row[5] in ("crashed", "held")]'
        new = '''    if fault == "pre_log":
        w.execute("INSERT INTO recovery_log VALUES(?,?)", (step, "scan"))
        w.commit()
        w.execute("BEGIN IMMEDIATE")
''' + old
        changed = mutant((old, new), ('''        _fault(st, "pre_log")
        st["recovery_log_gaps"] += 1''', '''        _fault(st, "pre_log")'''))
        rows = self.assert_mutant_rejected(changed)
        self.assertEqual(next(r for r in rows if r['scenario'] == 'W02')['recovery_log_rows'], 4)

    def test_mutation_relative_recovery_timing_breaks_cut_guardrail(self):
        # Rebase script offsets from assumed effect step 2 onto actual t_effect.
        # scan@10 becomes 11 or 12, straddling the base lease expiry boundary.
        old = '        kind, step_v, param = op[0], op[1], op[2]'
        changed = mutant((old, old + '\n        step_v = t_effect + step_v - 2'))
        rows = self.assert_mutant_rejected(changed)
        with self.assertRaises(AssertionError):
            self.assert_cut_invariance(rows)

    def test_mutation_no_pin_wrongly_injects_lease_fault(self):
        old = '    lease_acquired = 0\n    if pinned:'
        new = '''    lease_acquired = 0
    if not pinned and opts.get("fault") == "mid_lease":
        _fault(st, "mid_lease")
        st["recovery_log_gaps"] += 1
        st["reentry_blocked"] += 1
        return
    if pinned:'''
        rows = self.assert_mutant_rejected(mutant((old, new)))
        with self.assertRaises(AssertionError):
            self.assert_no_pin_inert(rows)

    def test_mutation_base_delivery_breaks_correctness_guardrail(self):
        old = '    slot_u, valid_at_U = observe(x, t_u)'
        rows = self.assert_mutant_rejected(mutant((old, '    delivered = "B"\n' + old)))
        self.assertGreater(sum(r['wrong_delivery_at_U'] for r in rows), 0)

    def test_three_expected_value_mutations_independent_oracle(self):
        for sid, field in [('W02', 'recovery_log_gaps'), ('W04', 'refs_leaked_after_recovery'),
                           ('W06', 'untracked_refs')]:
            with self.subTest(sid=sid):
                changed = copy.deepcopy(self.expected)
                unit = next(u for u in changed['units'] if u[2] == sid)
                unit[changed['fields'].index(field)] += 1
                self.assertEqual(oracle_decision(self.rows, changed), 'COUNTEREXAMPLE')
                with self.assertRaises(AssertionError):
                    self.assert_oracle(self.rows, changed)

    def test_protocol_supported(self):
        self.assert_status(model.protocol_check(self.rows), 'SUPPORTED')

    def test_protocol_value_and_type_counterexample_precedence(self):
        for value in (2, True):
            wrong = copy.deepcopy(self.rows)
            wrong[0]['effect_executed'] = value
            with tempfile.TemporaryDirectory() as tmp:
                result = model.protocol_check(wrong, archive=Path(tmp) / 'absent')
            self.assert_status(result, 'COUNTEREXAMPLE')
            self.assertIn('archive missing', result['unavailable'])

    def test_protocol_missing_plan_archive_and_invalid_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            absent = Path(tmp) / 'absent'
            self.assert_status(model.protocol_check(self.rows, plan=absent), 'INDETERMINATE')
            self.assert_status(model.protocol_check(self.rows, archive=absent), 'INDETERMINATE')
            absent.write_text('not JSON\n')
            self.assert_status(model.protocol_check(self.rows, archive=absent), 'INDETERMINATE')
            self.assert_status(model.protocol_check(self.rows, plan=absent), 'INDETERMINATE')

    def test_protocol_short_long_shape_and_order(self):
        swapped = copy.deepcopy(self.rows)
        swapped[0], swapped[1] = swapped[1], swapped[0]
        reversed_fields = copy.deepcopy(self.rows)
        reversed_fields[0] = dict(reversed(list(reversed_fields[0].items())))
        missing = copy.deepcopy(self.rows)
        del missing[0]['recovery_steps']
        for rows in (self.rows[:-1], self.rows + self.rows[:1], swapped, reversed_fields, missing):
            with self.subTest(length=len(rows)):
                self.assert_status(model.protocol_check(rows), 'INDETERMINATE')

    def test_protocol_archive_sha_shape_and_budget(self):
        raw = ARCHIVE.read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'wrong.jsonl'
            for content in (raw + b'\n', b'{}\n', b'x' * (model.MAX_BYTES + 1)):
                target.write_bytes(content)
                self.assert_status(model.protocol_check(self.rows, archive=target), 'INDETERMINATE')
        with patch.object(model, 'MAX_BYTES', 130898):
            self.assert_status(model.protocol_check(self.rows), 'INDETERMINATE')

    def test_other_protected_scope_v1_1(self):
        self.assertEqual(set(model.OTHER_PROTECTED_SHA256), {
            'Makefile',
            'benchmark/pin-revalidate-faults-plan.md',
            'benchmark/pin-revalidate-faults-results.jsonl',
            'benchmark/pin_revalidate_faults.py',
            'benchmark/pin_revalidate_faults_capture.py',
            'research/pin-revalidate-faults.md',
            'test_pin_revalidate_faults.py',
        })

    def test_protocol_protected_drift_and_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mapping = dict(model.PROTECTED_SHA256, **model.OTHER_PROTECTED_SHA256)
            for file in mapping:
                target = root / file
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes((ROOT / file).read_bytes())
            self.assertEqual(model.protected_errors(root), [])
            file = root / next(iter(model.PROTECTED_SHA256))
            file.write_bytes(file.read_bytes() + b'\n')
            self.assert_status(model.protocol_check(self.rows, root=root), 'INDETERMINATE')
            file.unlink()
            self.assert_status(model.protocol_check(self.rows, root=root), 'INDETERMINATE')

    def test_protocol_plan_oracle_and_config_tampering(self):
        text = PLAN.read_text()
        for sid in ('W02', 'W04', 'W06'):
            changed = copy.deepcopy(self.expected)
            unit = next(u for u in changed['units'] if u[2] == sid)
            unit[changed['fields'].index('recovery_log_gaps')] += 1
            original_json = re.search(r'EXPECTATIONS_JSON\n```json\n(.*?)\n```', text, re.S).group(1)
            edited = text.replace(original_json, json.dumps(changed))
            with self.subTest(sid=sid), tempfile.TemporaryDirectory() as tmp:
                target = Path(tmp) / 'plan.md'
                target.write_text(edited)
                result = model.protocol_check(self.rows, plan=target)
                self.assert_status(result, 'INDETERMINATE')
                self.assertIn('frozen EXPECTATIONS_JSON changed', result['unavailable'])
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'plan.md'
            target.write_text(text.replace('CONFIG_SHA256=' + model.CONFIG_SHA256, 'CONFIG_SHA256=' + '0' * 64))
            self.assert_status(model.protocol_check(self.rows, plan=target), 'INDETERMINATE')
        with patch.object(model, 'PIN_LEASE_TTL', 13):
            result = model.protocol_check(self.rows)
            self.assert_status(result, 'INDETERMINATE')
            self.assertIn('script/constants/paths/fields drift', result['unavailable'])

    def test_protocol_insufficient_replay_and_generator_failure(self):
        for replay in (self.rows[:-1], []):
            with patch.object(model, 'run_matrix', return_value=iter(replay)):
                self.assert_status(model.protocol_check(self.rows), 'INDETERMINATE')
        with patch.object(model, 'run_matrix', side_effect=RuntimeError('injected replay failure')):
            self.assert_status(model.protocol_check(self.rows), 'INDETERMINATE')

    def test_capture_success_existing_and_dangling_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'rows.jsonl'
            capture.capture(target)
            self.assertEqual(target.read_bytes(), ARCHIVE.read_bytes())
            with self.assertRaises(FileExistsError):
                capture.capture(target)
            self.assertEqual(list(Path(tmp).iterdir()), [target])
            target.unlink()
            target.symlink_to(Path(tmp) / 'absent')
            with self.assertRaises(FileExistsError):
                capture.capture(target)

    def test_capture_generator_failures_cleanup(self):
        def broken():
            yield self.rows[0]
            raise RuntimeError('injected generator failure')
        wrong = copy.deepcopy(self.rows)
        wrong[0]['refs_reclaimed'] = 0
        for generator in (broken, lambda: iter(self.rows[:-1]),
                          lambda: iter(self.rows + self.rows[:1]), lambda: iter(wrong)):
            with self.subTest(generator=generator), tempfile.TemporaryDirectory() as tmp:
                with patch.object(capture, 'run_matrix', generator):
                    with self.assertRaises(RuntimeError):
                        capture.capture(Path(tmp) / 'rows.jsonl')
                self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_capture_fsync_replace_failures_cleanup(self):
        for operation in ('fsync', 'replace'):
            with self.subTest(operation=operation), tempfile.TemporaryDirectory() as tmp:
                with patch.object(capture.os, operation, side_effect=OSError('injected I/O failure')):
                    with self.assertRaises(OSError):
                        capture.capture(Path(tmp) / 'rows.jsonl')
                self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_capture_exact_byte_boundary(self):
        for limit, success in ((130899, True), (130898, False)):
            with self.subTest(limit=limit), tempfile.TemporaryDirectory() as tmp:
                target = Path(tmp) / 'rows.jsonl'
                with patch.object(capture, 'MAX_BYTES', limit):
                    if success:
                        capture.capture(target)
                        self.assertEqual(target.read_bytes(), ARCHIVE.read_bytes())
                    else:
                        with self.assertRaises(RuntimeError):
                            capture.capture(target)
                        self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_capture_protection_rechecked_before_publication(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(capture, 'protected_errors', side_effect=[[], ['changed']]):
                with self.assertRaises(RuntimeError):
                    capture.capture(Path(tmp) / 'rows.jsonl')
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_initial_capture_only_suspends_missing_archive(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'rows.jsonl'
            absent = Path(tmp) / 'absent'
            def initial(rows):
                result = model.protocol_check(rows, archive=absent)
                self.assert_status(result, 'INDETERMINATE')
                self.assertEqual(result['unavailable'], ['archive missing'])
                return result
            with patch.object(capture, 'protocol_check', initial):
                capture.capture(target)
            self.assertEqual(target.read_bytes(), ARCHIVE.read_bytes())

    def test_capture_replay_failure_prevents_publication(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(model, 'run_matrix', return_value=iter(self.rows[:-1])):
                with self.assertRaises(RuntimeError):
                    capture.capture(Path(tmp) / 'rows.jsonl')
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_capture_order_flush_fsync_replace(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'rows.jsonl'
            original_fsync, original_replace = capture.os.fsync, capture.os.replace
            events = []
            def fsync(fd):
                events.append('fsync')
                temporary = next(Path(tmp).iterdir())
                self.assertEqual(temporary.read_bytes(), ARCHIVE.read_bytes())
                self.assertFalse(target.exists())
                original_fsync(fd)
            def replace(source, destination):
                self.assertEqual(events, ['fsync'])
                events.append('replace')
                original_replace(source, destination)
            with patch.object(capture.os, 'fsync', fsync), patch.object(capture.os, 'replace', replace):
                capture.capture(target)
            self.assertEqual(events, ['fsync', 'replace'])

    def test_protected_hashes_configuration_and_readme_prefix(self):
        self.assertEqual(model.protected_errors(), [])
        self.assertEqual(model.object_signature(model.configuration()), model.CONFIG_SHA256)
        text = PLAN.read_text()
        before = json.loads(re.search(r'README_BEFORE_JSON[^\n]*\n```json\n(.*?)\n```', text, re.S).group(1)).encode()
        digest = re.search(r'README_BEFORE_SHA256=([a-f0-9]{64})', text).group(1)
        self.assertEqual(hashlib.sha256(before).hexdigest(), digest)
        now = (ROOT / 'research/README.md').read_bytes()
        self.assertTrue(now.startswith(before))
        suffix = now[len(before):]
        self.assertEqual(suffix.count(b'\n'), 1)
        self.assertTrue(suffix.endswith(b'\n'))
        self.assertIn(b'(pin-revalidate-recovery-faults.md)', suffix)


if __name__ == '__main__':
    unittest.main()
