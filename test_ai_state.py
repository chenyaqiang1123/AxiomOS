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


class ReviewAudit(unittest.TestCase):
    def setUp(self):
        self.data = json.loads((ROOT/'prefix-samples.json').read_text())['data']

    def test_first_occurrence_must_miss(self):
        t = self.data[0]
        for row in t['rows']:
            row[5] = t['info']['blocks'] - t['info']['paths'] + 1
        with self.assertRaisesRegex(ValueError, 'invalid totals'):
            trace_report(self.data)

    def test_too_few_paths(self):
        self.data[0]['info']['paths'] = 1
        with self.assertRaisesRegex(ValueError, 'invalid metadata'):
            trace_report(self.data)

    def test_ceiling_cannot_grow(self):
        for row in self.data[0]['rows']:
            if row[1] == 0:
                row[5] = 105582
        with self.assertRaisesRegex(ValueError, 'increasing publication'):
            trace_report(self.data)

    def test_reject_fractional_counts_and_reverse_gaps(self):
        row = self.data[0]['rows'][1]
        row[4] -= 1
        row[6] = 1
        with self.assertRaises(ValueError):
            trace_report(self.data)
        row[4] = float(row[3])
        row[6] = 0
        with self.assertRaises(ValueError):
            trace_report(self.data)

    def test_overlap_multiplicity(self):
        from benchmark.prefix_audit import overlap
        self.assertEqual(overlap(['a', 'a', 'b'], ['a', 'a', 'a', 'c']),
                         dict(distinct=1, paired=2, conversation=2, toolagent=3))

    def test_tie_order_affects_future_only(self):
        from benchmark.prefix_audit import reordered
        rows, _ = fixture([(1,[1],512), (1,[2],512), (2,[1],512)])
        self.assertEqual(simulate(rows, 1, 0, False), [0,0,1,0])
        self.assertEqual(simulate(reordered(rows, 'reverse'), 1, 0, False), [1,1,1,0])

    def test_review_archive(self):
        from benchmark.prefix_replay import PIN
        audit = json.loads((ROOT/'prefix-audit.json').read_text())
        self.assertEqual(audit['pin'], PIN)
        self.assertEqual(audit['raw'], audit['exact'])
        self.assertEqual(audit['exact']['paired'], 6)
        for trace in self.data:
            name = trace['name']
            case = audit['traces'][name]
            source = trace['rows'][8:10]
            for kind in ('reverse', 'shuffle'):
                rows = case[kind]
                for row, base in zip(rows, source):
                    self.assertEqual(row[2], base[5])
                    self.assertTrue(0 <= row[1] <= row[0] <= row[2])
                if name == 'toolagent':
                    gain = 51200*(rows[1][1]-rows[0][1])/trace['info']['tokens']
                    self.assertTrue(.1 < gain < 1)
            if name != 'synthetic':
                ex = case['exclusive']
                self.assertEqual(ex['info']['requests'] + audit['exact'][name],
                                 trace['info']['requests'])
                self.assertLess(51200*(ex['rows'][1][1]-ex['rows'][0][1]),
                                ex['info']['tokens'])

    def test_semantic_mix_and_receipt_limits(self):
        from benchmark.recovery_limits import report
        r = report()
        self.assertEqual(r, json.loads((ROOT/'recovery-limits.json').read_text()))
        self.assertTrue(r['mixed_manifest']['accepted'])
        self.assertGreater(r['mixed_manifest']['parameter_error'], 0)
        self.assertEqual(r['receipt']['action'], 'reuse_receipt')
        for condition in ('changed', 'missing', 'absent_result'):
            self.assertEqual(r['receipt'][condition], 'reconcile')
