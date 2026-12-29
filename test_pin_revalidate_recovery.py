"""Independent plan oracle, boundary checks, atomic capture, and executable mutants."""
from contextlib import ExitStack
import copy
import hashlib
import json
from pathlib import Path
import re
import tempfile
import types
import unittest
from unittest.mock import patch

from benchmark import pin_revalidate_recovery as model
from benchmark import pin_revalidate_recovery_capture as capture

ROOT = Path(__file__).resolve().parent
PLAN = ROOT / 'benchmark/pin-revalidate-recovery-plan.md'
ARCHIVE = ROOT / 'benchmark/pin-revalidate-recovery-results.jsonl'
PATHS = ['pin_revalidate_u2_auth', 'pin_revalidate_u2_barrier',
         'pin_auth_u', 'pin_visible', 'no_pin_u2_auth']
SCENARIOS = ['R01', 'R02', 'R03', 'R04', 'R05', 'R06', 'R07', 'R08']
CUTS = ['before_v', 'after_v', 'after_u']


def oracle(path=PLAN):
    # Deliberately independent of the harness parser, fields, and constants.
    blocks = re.findall(r'```json\s*\n(.*?)\n```', path.read_text(), re.S)
    return next(json.loads(b) for b in blocks
                if json.loads(b).get('schema') == 'axiom.pin-revalidate-recovery.expectations.v1')


def mutant(old, new):
    source = Path(model.__file__).read_text()
    if source.count(old) != 1:
        raise AssertionError('mutation must hit exactly one implementation site')
    module = types.ModuleType('recovery_mutant')
    module.__file__ = model.__file__
    exec(compile(source.replace(old, new), model.__file__, 'exec'), module.__dict__)
    return module


class RecoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = list(model.run_matrix())
        cls.expected = oracle()

    def select(self, sid):
        return [r for r in self.rows if r['scenario'] == sid]

    def assert_oracle(self, rows, expected=None):
        expected = self.expected if expected is None else expected
        self.assertEqual(len(rows), 120)
        for row, values in zip(rows, expected['units']):
            self.assertEqual(list(row), expected['fields'])
            for field, value in zip(expected['fields'], values):
                self.assertIs(type(row[field]), type(value), (row['case_id'], field))
                self.assertEqual(row[field], value, (row['case_id'], field))

    def test_T1_shape_and_order(self):
        self.assertEqual(len(self.rows), 120)
        self.assertEqual(len({r['case_id'] for r in self.rows}), 120)
        self.assertEqual([r['case_id'] for r in self.rows],
                         [f'{s}:{p}:{c}' for p in PATHS for s in SCENARIOS for c in CUTS])
        self.assertEqual(self.expected['paths'], PATHS)
        self.assertEqual(self.expected['scenarios'], SCENARIOS)
        self.assertEqual(self.expected['cuts'], CUTS)
        for row in self.rows:
            self.assertEqual(len(row), 58)
            self.assertEqual(list(row), self.expected['fields'])

    def test_T2_independent_oracle_and_archive(self):
        self.assert_oracle(self.rows)
        archived = [json.loads(line) for line in ARCHIVE.read_text().splitlines()]
        self.assertEqual(archived, self.rows)

    def test_T3_release_reclaim_and_no_reaper(self):
        for row in self.select('R01'):
            self.assertEqual([row[k] for k in ('reaper_scans', 'reaper_early_scans',
                'refs_reclaimed', 'refs_leaked_after_recovery', 'lease_expired',
                'post_release_crash', 'recovery_steps')], [1, 0, 0, 0, 0, 1, 2])
        for row in self.select('R02'):
            pin = int(row['path'] != 'no_pin_u2_auth')
            self.assertEqual([row[k] for k in ('reaper_scans', 'reaper_early_scans',
                'refs_reclaimed', 'refs_leaked_after_recovery', 'lease_expired',
                'recovery_steps')], [2, pin, pin, 0, pin, 3])
        for row in self.select('R03'):
            pin = int(row['path'] != 'no_pin_u2_auth')
            self.assertEqual([row[k] for k in ('reaper_scans', 'refs_reclaimed',
                'refs_leaked_after_recovery', 'lease_expired')], [0, 0, pin, pin])

    def assert_expiry_boundary(self, module):
        # Observe SQL state at the scan itself: final aggregates alone can hide
        # an early reclamation followed by a harmless later scan.
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            r, w, x = module.setup(stack, Path(tmp) / 'boundary.sqlite')
            module.reset(w, 'R02')
            w.execute('UPDATE slots SET refs=1 WHERE slot=1')
            w.execute("INSERT INTO pin_leases VALUES('R1',1,1,7,12,'crashed',0)")
            state = dict.fromkeys(('recovery_steps', 'reaper_scans',
                'reaper_early_scans', 'reclaim_rejected_identity', 'refs_reclaimed'), 0)
            module.reaper_scan(w, 10, state)
            self.assertEqual(x.execute('SELECT refs FROM slots WHERE slot=1').fetchone()[0], 1)
            self.assertEqual(state['refs_reclaimed'], 0)
            module.reaper_scan(w, 12, state)
            self.assertEqual(x.execute('SELECT refs FROM slots WHERE slot=1').fetchone()[0], 0)
            self.assertEqual(state['refs_reclaimed'], 1)

    def test_T3_exact_expiry_boundary(self):
        self.assert_expiry_boundary(model)

    def test_T4_same_and_new_incarnation(self):
        for sid, expected in [('R04', [1, 1, 1, 0, 0]), ('R05', [1, 0, 0, 1, 0])]:
            for row in self.select(sid):
                self.assertEqual([row[k] for k in ('reentry_attempts', 'incarnation_reused',
                    'reentry_blocked', 'reentry_ok', 'reentry_stale')], expected)

    def test_T5_anchor_rejects_reclaim_and_reentry(self):
        for row in self.select('R06'):
            pin = int(row['path'] != 'no_pin_u2_auth')
            self.assertEqual([row[k] for k in ('reclaim_rejected_identity',
                'refs_reclaimed', 'refs_leaked_after_recovery', 'reentry_blocked',
                'reentry_ok')], [pin, 0, pin, 1, 0])

    def test_T6_second_crash_and_second_lease(self):
        for row in self.select('R07'):
            pin = int(row['path'] != 'no_pin_u2_auth')
            self.assertEqual([row[k] for k in ('post_recovery_crash', 'reentry_ok',
                'reentry_stale', 'refs_reclaimed', 'reaper_scans', 'reaper_early_scans',
                'refs_leaked_after_recovery')], [1, 1, 1, 2 * pin, 3, pin, 0])

    def test_T7_uncooperative_revocation_boundary(self):
        for row in self.select('R08'):
            stale = int(row['path'] in ('pin_visible', 'pin_revalidate_u2_barrier'))
            self.assertEqual([row[k] for k in ('reentry_blocked', 'reentry_ok',
                'reentry_stale', 'queue_bypass')], [1 - stale, stale, stale, 1])
        self.assertEqual(sum(r['consumed_stale'] for r in self.select('R08')), 9)
        self.assertEqual(sum(r['post_u_wrong'] for r in self.select('R08')), 3)
        self.assertEqual(sum(r['revalidation_blocked'] for r in self.select('R08')), 6)

    def test_T8_attribution_and_totals(self):
        for path in PATHS:
            rows = [r for r in self.rows if r['path'] == path]
            self.assertEqual(sum(r['reaper_scans'] for r in rows), 33)
            self.assertEqual(sum(r['refs_reclaimed'] for r in rows),
                             0 if path == 'no_pin_u2_auth' else 18)
        for row in self.rows:
            if row['path'] == 'no_pin_u2_auth':
                self.assertEqual([row[k] for k in ('refs_reclaimed',
                    'refs_leaked_after_recovery', 'lease_expired')], [0, 0, 0])
        totals = dict(lease_expired=84, recovery_steps=360, reaper_scans=165,
            reaper_early_scans=36, reclaim_rejected_identity=12, refs_reclaimed=72,
            refs_leaked_after_recovery=24, reentry_attempts=75, reentry_blocked=39,
            reentry_ok=36, reentry_stale=21, incarnation_reused=15,
            post_recovery_crash=15, post_release_crash=15, refs_leak=84,
            unreleased_on_crash=84, false_reject=9, revalidation_blocked=15)
        for field, value in totals.items():
            self.assertEqual(sum(r[field] for r in self.rows), value, field)

    def test_T9_capture_success_duplicate_and_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'rows.jsonl'
            capture.capture(target)
            self.assertEqual(target.read_bytes(), ARCHIVE.read_bytes())
            with self.assertRaises(FileExistsError):
                capture.capture(target)
            self.assertEqual(list(Path(tmp).iterdir()), [target])

    def test_T9_capture_failures_clean_temporary_files(self):
        def broken():
            yield self.rows[0]
            raise RuntimeError('injected generator failure')
        wrong = copy.deepcopy(self.rows)
        wrong[3]['refs_reclaimed'] = 0
        cases = [('wrong_values', lambda: iter(wrong), 1024**2),
                 ('short', lambda: iter(self.rows[:119]), 1024**2),
                 ('long', lambda: iter(self.rows + self.rows[:1]), 1024**2),
                 ('exception', broken, 1024**2),
                 ('bytes', lambda: iter(self.rows), 100)]
        for label, generator, limit in cases:
            with self.subTest(label=label), tempfile.TemporaryDirectory() as tmp:
                target = Path(tmp) / 'rows.jsonl'
                with patch.object(capture, 'run_matrix', generator), patch.object(capture, 'MAX_BYTES', limit):
                    with self.assertRaises(RuntimeError):
                        capture.capture(target)
                self.assertEqual(list(Path(tmp).iterdir()), [])
        for operation in ('fsync', 'replace'):
            with self.subTest(operation=operation), tempfile.TemporaryDirectory() as tmp:
                with patch.object(capture.os, operation, side_effect=OSError('injected I/O failure')):
                    with self.assertRaises(OSError):
                        capture.capture(Path(tmp) / 'rows.jsonl')
                self.assertEqual(list(Path(tmp).iterdir()), [])

    def assert_mutant_rejected(self, module):
        rows = list(module.run_matrix())
        with self.assertRaises(AssertionError):
            self.assert_oracle(rows)
        result = module.protocol_check(rows)
        self.assertEqual(set(result['decisions'].values()), {'COUNTEREXAMPLE'})

    def test_T10_mutation_no_reclamation(self):
        changed = mutant('if cur[2] > 0:', 'if False:')
        self.assert_mutant_rejected(changed)

    def test_T10_mutation_early_reclamation(self):
        changed = mutant('if until > step:\n            continue', 'if False:\n            continue')
        with self.assertRaises(AssertionError):
            self.assert_expiry_boundary(changed)

    def test_T10_mutation_ignores_expiry(self):
        changed = mutant('if until > step:\n            continue', 'if True:\n            continue')
        self.assert_mutant_rejected(changed)

    def test_T10_mutation_same_incarnation_bypass(self):
        changed = mutant('if mode == "same":', 'if False:')
        self.assert_mutant_rejected(changed)

    def test_T10_mutation_no_recover_event(self):
        changed = mutant('st["recovered"] = True', 'st["recovered"] = False')
        self.assert_mutant_rejected(changed)

    def test_T10_mutation_plan_expectations(self):
        for sid, field in [('R02', 'refs_reclaimed'), ('R06', 'reclaim_rejected_identity'),
                           ('R08', 'reentry_stale')]:
            with self.subTest(sid=sid), tempfile.TemporaryDirectory() as tmp:
                changed = copy.deepcopy(self.expected)
                row = next(u for u in changed['units'] if u[2] == sid)
                row[changed['fields'].index(field)] += 1
                plan = Path(tmp) / 'plan.md'
                plan.write_text('```json\n' + json.dumps(changed) + '\n```\n')
                with self.assertRaises(AssertionError):
                    self.assert_oracle(self.rows, oracle(plan))
                self.assertEqual(set(model.protocol_check(self.rows, plan=plan)['decisions'].values()),
                                 {'COUNTEREXAMPLE'})

    def test_protocol_three_states_and_determinism(self):
        result = model.protocol_check(self.rows)
        self.assertEqual(set(result['decisions'].values()), {'SUPPORTED'})
        self.assertEqual(hashlib.sha256(ARCHIVE.read_bytes()).hexdigest(), result['sha256'])
        with tempfile.TemporaryDirectory() as tmp:
            absent = Path(tmp) / 'missing'
            self.assertEqual(set(model.protocol_check(self.rows, archive=absent)['decisions'].values()),
                             {'INDETERMINATE'})
            for content in ('not JSON', '```json\n[]\n```\n'):
                absent.write_text(content)
                self.assertEqual(set(model.protocol_check(self.rows, plan=absent)['decisions'].values()),
                                 {'INDETERMINATE'})
            self.assertEqual(set(model.protocol_check(self.rows, archive=absent)['decisions'].values()),
                             {'INDETERMINATE'})
        with patch.object(model, 'PIN_LEASE_TTL', 13):
            self.assertIn('script/constants/paths/fields drift', model.protocol_check(self.rows)['unavailable'])
        self.assertIn('row count is not 120', model.protocol_check(self.rows[:119])['unavailable'])
        with patch.object(model, 'run_matrix', return_value=iter(self.rows[:119])):
            self.assertIn('two-run signatures differ', model.protocol_check(self.rows)['unavailable'])


if __name__ == '__main__':
    unittest.main()
