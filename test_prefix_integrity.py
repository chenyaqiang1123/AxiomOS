"""Post-review regression cases. Never change stored experiment results."""
from copy import deepcopy
from fnmatch import fnmatchcase
from itertools import product
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from benchmark.prefix_integrity import archive, calendar, same_tree, ROOT
from benchmark.prefix_replay import CAPS, DELAYS, PIN, encode, simulate
from benchmark.prefix_results import gate, report, validate_counts, PRIMARY
from benchmark.prefix_verify import dependence, verify


class Totals(unittest.TestCase):
    def setUp(self):
        self.data = archive('prefix-samples.json')['data']
        self.rows = self.data[0]['rows']

    def test_same_timestamp_and_inclusive_deadline(self):
        req, _ = encode(json.dumps(dict(timestamp=t, input_length=512, hash_ids=[5]))
                        for t in (1, 1, 2, 1000, 1001, 10001))
        bounds = calendar(req)
        self.assertEqual(bounds, dict(first_ties=1, longest=1,
                                       upper={'0': 4, '1000': 2, '10000': 1}))
        for delay in DELAYS:
            self.assertEqual(simulate(req, 1, delay, False)[2], bounds['upper'][str(delay)])

    def test_small_replays_respect_bounds(self):
        # Exhaustive over a small constructed alphabet only, including shared
        # children under different parents and an empty path.
        paths = [[], [1], [1, 2, 3], [2, 2, 3]]
        for seq in product(paths, repeat=4):
            req, info = encode(json.dumps(dict(timestamp=t, input_length=512*len(ids),
                                               hash_ids=ids))
                               for t, ids in zip((0, 0, 1000, 10000), seq))
            limits = calendar(req)
            for delay, rev in product(DELAYS, (False, True)):
                previous = [0, 0]
                for cap in (1, 2, 3):
                    row = simulate(req, cap, delay, rev)
                    self.assertEqual(row[2], limits['upper'][str(delay)])
                    validate_counts(row, cap, rev, info, limits['longest'])
                    self.assertGreaterEqual(row[0], previous[0])
                    self.assertGreaterEqual(row[1], previous[1])
                    previous = row

    def test_tied_first_appearances_are_all_misses(self):
        for row in self.rows:
            if row[1] == 0:
                row[5] = 105592
        with self.assertRaisesRegex(ValueError, 'simultaneous'):
            report(self.data)

    def test_monotone_but_wrong_publication(self):
        for row in self.rows:
            if row[1] == 10000:
                row[5] = 105426
        with self.assertRaisesRegex(ValueError, 'publication time'):
            report(self.data)

    def test_capacity_inclusion_for_both_counts(self):
        for hits, useful, gaps in ((13190, 13190, 0), (13258, 13190, 1)):
            self.rows[6][3:] = [hits, useful, 105583, gaps]
            with self.assertRaisesRegex(ValueError, 'capacity regression'):
                report(self.data)

    def test_one_gap_cannot_hide_more_than_capacity(self):
        self.rows[0][4] = 12233
        with self.assertRaisesRegex(ValueError, 'orphan hits'):
            report(self.data)

    def test_fragment_needs_a_published_missing_ancestor(self):
        self.rows[12][3:] = [105583, 105582, 105583, 1]
        with self.assertRaisesRegex(ValueError, 'published ancestor'):
            report(self.data)

    def test_fragment_exact_boundary(self):
        info = dict(blocks=6, paths=3, requests=2)
        validate_counts([2, 0, 3, 1], 2, False, info, 3)
        validate_counts([2, 2, 3, 0], 2, True, info, 3)
        with self.assertRaisesRegex(ValueError, 'orphan hits'):
            validate_counts([2, 0, 3, 1], 1, False, info, 3)
        with self.assertRaisesRegex(ValueError, 'orphan hits'):
            validate_counts([2, 0, 3, 1], 2, False, info, 2)

    def test_valid_original_sweep_and_all_bindings(self):
        self.assertEqual(verify(), dict(replayed=False, historical_gate=False))
        self.assertFalse(report(self.data)['passes'])
        self.assertEqual([t['rows'][9][4]-t['rows'][8][4] for t in self.data], [168, 435, 85])

    def test_gate_requires_both_online_traces_and_all_settings(self):
        # Constructed totals only. Passing the gate cannot authenticate a sweep.
        for i in (0, 2):
            trace = self.data[i]
            minimum = (trace['info']['tokens'] + 51199) // 51200
            base, candidate = trace['rows'][8:10]
            candidate[3:5] = [base[4] + minimum] * 2
            self.assertEqual(report(self.data)['passes'], i == 2)
        candidate[3:5] = [base[4] + minimum - 1] * 2
        self.assertFalse(report(self.data)['passes'])
        candidate[3:5] = [base[4] + minimum] * 2
        low, high = self.rows[:2]
        high[3:5] = [low[4] - 2829] * 2
        self.assertFalse(report(self.data)['passes'])

    def test_exact_gate_including_both_boundaries(self):
        deltas = {(c,d): 0 for c in CAPS for d in DELAYS}
        deltas[PRIMARY] = 2828
        one = 2828*51200
        self.assertEqual(round(one/(one+1), 6), 1.0)
        self.assertFalse(gate(deltas, one+1))
        self.assertTrue(gate(deltas, one))
        self.assertTrue(gate(deltas, one-1))
        deltas[1024, 0] = -2828
        self.assertEqual(round(-one/(one-1), 6), -1.0)
        self.assertFalse(gate(deltas, one-1))
        self.assertTrue(gate(deltas, one))
        deltas[PRIMARY] += 1
        self.assertTrue(gate(deltas, one+1))


class Bindings(unittest.TestCase):
    def test_mutated_audit_bytes(self):
        with TemporaryDirectory() as folder:
            p = Path(folder)/'prefix-audit.json'
            a = archive(p.name)
            a['traces']['conversation']['reverse'][0][3] += 1
            p.write_text(json.dumps(a))
            with self.assertRaisesRegex(ValueError, 'archive drift'):
                archive(p.name, p.parent)

    def test_audit_entry_rejects_recomputed_drift(self):
        from benchmark.prefix_audit import verify_audit
        value = archive('prefix-audit.json')
        with patch('benchmark.prefix_audit.collect', return_value=value):
            self.assertEqual(verify_audit(None), value)
            value['traces']['toolagent']['shuffle'][1][1] += 1
            with self.assertRaisesRegex(ValueError, 'audit.traces.toolagent.shuffle'):
                verify_audit(None)

    def test_complete_comparison(self):
        original = archive('prefix-audit.json')
        for path, value in [
            (('without_time', 'paired'), 5),
            (('traces','conversation','tied_rows'), 0),
            (('traces','conversation','reverse',0,3), 8),
            (('traces','toolagent','exclusive','info','tokens'), 99),
            (('traces','synthetic','shuffle',1,3), False),
            (('traces','synthetic','shuffle'), []),
            (('traces','toolagent','exclusive','rows',0,0), 0),
        ]:
            changed = deepcopy(original)
            node = changed
            for part in path[:-1]:
                node = node[part]
            node[path[-1]] = value
            with self.assertRaisesRegex(ValueError, 'mismatch'):
                same_tree(original, changed)

    def test_dependent_samples_and_inconsistent_pairing(self):
        def row(ids):
            return dict(timestamp=1,input_length=512,output_length=3,hash_ids=ids)
        a, b = row([1, 2]), row([4, 5])
        d = dependence([a,a], [b,b])
        self.assertEqual((d['matched'], d['ambiguous_keys']), (2,1))
        self.assertEqual(d['complete']['positions'], 2)
        self.assertEqual(d['provided']['positions'], 4)
        with self.assertRaisesRegex(ValueError, 'ambiguous pairing'):
            dependence([a, row([1, 3])], [b,b])

    def test_ci_paths_and_verification(self):
        text = (ROOT.parent/'.github/workflows/ai-state.yml').read_text()
        for start, stop in [('  push:', '  pull_request:'), ('  pull_request:', 'permissions:')]:
            section = text.split(start, 1)[1].split(stop, 1)[0]
            paths = [line.split("'")[1] for line in section.splitlines()
                     if line.startswith("      - '")]
            for name in ('benchmark/__init__.py', 'benchmark/state_trials.py',
                         'benchmark/state-trials.json', 'benchmark/recovery_limits.py',
                         'benchmark/recovery-limits.json', 'benchmark/prefix_replay.py', 'benchmark/prefix_results.py',
                         'benchmark/prefix_audit.py', 'benchmark/prefix_integrity.py',
                         'benchmark/prefix_verify.py', 'benchmark/prefix-samples.json',
                         'benchmark/prefix-results.json', 'benchmark/prefix-audit.json',
                         'benchmark/prefix-calendar.json', 'benchmark/prefix-dependence.json',
                         'benchmark/ai-state-plan.md', 'research/ai-state-review.md',
                         'research/ai-state-integrity.md', 'research/ai-state.md',
                         'test_ai_state.py', 'test_prefix_integrity.py', '.github/workflows/ai-state.yml'):
                self.assertTrue(any(fnmatchcase(name, p) for p in paths), name)
        self.assertIn('branches: [main]', text)
        self.assertIn('branches: [research/ai-state-validity]', text)
        self.assertIn('unittest -v test_ai_state test_prefix_integrity', text)
        self.assertIn('ref: ' + PIN, text)
        self.assertIn('benchmark.prefix_verify --traces source-traces/FAST25-release/traces', text)
        self.assertNotIn('contents: write', text)
        self.assertNotIn('pull_request_target:', text)
