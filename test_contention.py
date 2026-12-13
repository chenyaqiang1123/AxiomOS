import json
from pathlib import Path
import random
import unittest

from benchmark.contention import ARMS, BUILDS, REQUESTS, p99, summary


class ContentionTests(unittest.TestCase):
    def test_nearest_rank(self):
        self.assertEqual(p99(list(range(100, 0, -1))), 99)

    def test_archived_pilot(self):
        data = json.loads(Path('benchmark/contention-1.json').read_text())
        self.assertEqual(data['protocol'], 'contention-1')
        self.assertEqual(data['requests_per_trial'], REQUESTS)
        self.assertEqual(data['builds_per_trial'], BUILDS)
        rng = random.Random(data['seed'])
        rows = data['blocks']
        self.assertEqual(len(rows), 12)
        for block in rows:
            self.assertEqual(list(block), rng.sample(ARMS, len(ARMS)))
            for name, trial in block.items():
                samples = trial['request_ns']
                self.assertEqual(len(samples), REQUESTS)
                self.assertGreater(min(samples), 0)
                self.assertGreater(trial['build_wall_ns'], sum(samples))
                if name.endswith('_observe'):
                    self.assertIn(trial['late'], range(2 * BUILDS + 1))
        self.assertEqual(summary(rows), data['summary'])
