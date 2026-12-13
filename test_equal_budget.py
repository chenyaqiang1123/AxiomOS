import json
from pathlib import Path
import unittest

from benchmark.equal_budget import ARMS, p99, restrict, summarize


class EqualBudget(unittest.TestCase):
    def test_fresh_only(self):
        for count in (0, 4):
            for local in (True, False):
                self.assertEqual(restrict('os', count, local, True), count > 0)
                self.assertEqual(restrict('hints', count, local, True), local)
                self.assertEqual(restrict('hints', count, local, False), count > 0)
                self.assertFalse(restrict('default', count, local, True))
                self.assertTrue(restrict('static', count, local, True))

    def test_archive(self):
        rows = [json.loads(line) for line in Path('benchmark/equal-budget-1.jsonl').read_text().splitlines()]
        self.assertEqual(len(rows), 8)
        for i, block in enumerate(rows):
            self.assertEqual(block['block'], i)
            self.assertEqual(set(block['runs']), set(ARMS))
            self.assertEqual(len(set(block['cpus'])), 2)
            self.assertNotIn(block['control'], block['cpus'])
            for arm, row in block['runs'].items():
                self.assertEqual(row['compilers'], 19)
                self.assertGreaterEqual(len(row['rpc_us']), 100)
                self.assertGreater(p99(row), 0)
                self.assertEqual([x[2] for x in row['trace'] if x[2] is not None],
                                 [block['first'], not block['first']])
                for _, count, hint, single in row['trace']:
                    flag = not hint if arm == 'shuffled' and block['swap'] else hint
                    self.assertEqual(single, restrict(arm, count, flag, hint is not None))
            self.assertEqual(block['runs']['default']['pinned'], 0)
            self.assertEqual(block['runs']['static']['pinned'], 19)
        self.assertEqual(summarize(rows), json.loads(Path('benchmark/equal-budget-summary.json').read_text()))
