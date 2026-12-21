"""Known-result controls, independent from both historical gates."""
import json
import shutil
import subprocess
import unittest
from unittest.mock import patch

from benchmark.key_review import ROOT, bind, decompose, ledger, load, probe, report, review


class KeyReview(unittest.TestCase):
    def test_full_posthoc_evidence(self):
        records = review()
        self.assertEqual(records, json.loads((ROOT/'key-review.json').read_text()))
        self.assertEqual(len(records), 8)
        self.assertEqual(sum(v['capacity']['over'] for v in records.values()), 4895)
        for r in records.values():
            c = r['capacity']
            self.assertLessEqual(c['retained'], c['limit'])
            self.assertGreater(c['before_eviction'], c['limit'])
            self.assertEqual(r['wrong'], 0)

    def test_gnu_raw_string(self):
        if not shutil.which('cc') or b'clang' in subprocess.check_output(['cc', '--version']).lower():
            self.skipTest('GNU C control')
        self.assertEqual(probe()['equal'], [False, True, True, False, False])

    def test_cross_round_binding(self):
        original = load('earlier', 'x86_64')
        for field, index, col in (('objects', 0, 1), ('revs', 2, 2)):
            memo = load('earlier', 'x86_64', True)
            old = report(memo, True)
            memo[field][index][col] = 'a'*64
            self.assertEqual(old, report(memo, True))
            with self.assertRaisesRegex(ValueError, 'drift'):
                bind(original, memo)

    def test_cancelling_accounting_mutation(self):
        data = load('earlier', 'x86_64')
        modified = decompose(data)
        modified['gained_ms'] += 1
        modified['lost_ms'] -= 1
        self.assertAlmostEqual(modified['total_ms'], sum(
            modified[k+'_ms'] for k in ('gained', 'lost', 'both_miss', 'other')), places=3)
        with patch('benchmark.key_review.decompose', return_value=modified):
            with self.assertRaisesRegex(ValueError, 'accounting'):
                ledger(data, False)
