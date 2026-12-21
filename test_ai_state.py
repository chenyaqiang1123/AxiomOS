import json
import unittest

from benchmark.prefix_replay import encode, simulate
from benchmark.prefix_results import ROOT, report as trace_report
from benchmark.state_trials import report as state_report, resume_action


def fixture(rows):
    return encode(json.dumps(dict(timestamp=t, hash_ids=ids, input_length=n))
                  for t, ids, n in rows)


class PrefixTests(unittest.TestCase):
    def test_arrival_group_and_delay(self):
        requests, _ = fixture([(1,[1],512), (1,[1],512), (2,[1],512)])
        self.assertEqual(simulate(requests, 1, 0, False), [1,1,1,0])
        self.assertEqual(simulate(requests, 1, 1, True), [1,1,1,0])
        self.assertEqual(simulate(requests, 1, 2, False), [0,0,0,0])

    def test_missing_parent_and_tail(self):
        requests, info = fixture([(2,[1,2,3],1111), (1,[1,2,3],1111)])
        self.assertEqual(info['blocks'], 4)
        self.assertEqual(info['reordered'], 2)
        self.assertEqual(simulate(requests, 1, 0, False), [1,0,2,1])
        self.assertEqual(simulate(requests, 1, 0, True), [1,1,2,0])

    def test_identity_includes_parent(self):
        requests, info = fixture([(0,[1,3],1024), (2,[2,3],1024)])
        self.assertEqual(info['multiple_parents'], 1)
        self.assertEqual(simulate(requests, 8, 0, False), [0,0,0,0])

    def test_public_counts(self):
        sample = json.loads((ROOT/'prefix-samples.json').read_text())
        self.assertEqual(sample['sha'], 'eec9f87edc822285228911a9f520b5abd75276b0')
        data = sample['data']
        self.assertEqual(sum(x['info']['requests'] for x in data), 39632)
        self.assertEqual(trace_report(data), json.loads((ROOT/'prefix-results.json').read_text()))
        data[0]['rows'][0][4] = data[0]['rows'][0][3]+1
        with self.assertRaisesRegex(ValueError, 'invalid totals'):
            trace_report(data)
        data[0]['rows'].pop()
        with self.assertRaisesRegex(ValueError, 'incomplete sweep'):
            trace_report(data)


class RecoveryTests(unittest.TestCase):
    def test_training_and_effects(self):
        r = state_report()
        self.assertEqual(r, json.loads((ROOT/'state-trials.json').read_text()))
        error = r['training']['max_parameter_error']
        self.assertEqual(error['full'], 0)
        self.assertTrue(all(v > 0 for k,v in error.items() if k != 'full'))
        damaged = r['training']['recovery']['damaged']
        self.assertFalse(damaged['latest_exact'])
        self.assertEqual(damaged['committed_step'], 20)
        self.assertEqual(r['agent']['blind_effects'], 2)
        self.assertEqual(r['agent']['deduplicated_effects'], 1)

    def test_unknown_effect_requires_reconciliation(self):
        self.assertEqual(resume_action(True,True,False,False), 'reconcile')
        self.assertEqual(resume_action(True,False,True,True), 'reconcile')
        self.assertEqual(resume_action(False,True,True,True), 'reconcile')
        self.assertEqual(resume_action(True,True,True,False), 'reuse_receipt')
