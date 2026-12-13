"""No live controls or external source checkout are required for these checks."""
from collections import Counter
import json
from pathlib import Path
import tempfile
import unittest

from benchmark.weights import ARMS, decide, features, schedule, weight
from benchmark.weight_results import partition, predict, p99, summarize


class DecisionTests(unittest.TestCase):
    def test_same_protection_precedes_both_hints(self):
        for arm in ('os', 'hints', 'shuffled'):
            for hint in (None, False, True):
                self.assertEqual(decide(arm, [.9, .9, .20], hint), 50)
        self.assertEqual(decide('default', [1, 1, 1], True), 100)
        self.assertEqual(decide('static', [0, 0, 0], None), 50)

    def test_no_future_hint(self):
        idle = [0, 0, 0]
        busy = [.4, 0, .1]
        for flag in (None, False, True):
            self.assertEqual(decide('os', idle, flag), 100)
            self.assertEqual(decide('os', busy, flag), 200)
        for arm in ('hints', 'shuffled'):
            self.assertEqual(decide(arm, idle, True), 200)
            self.assertEqual(decide(arm, busy, False), 100)
            self.assertEqual(decide(arm, idle, None), 100)
            self.assertEqual(decide(arm, busy, None), 200)

    def test_time_normalization_and_tail_rank(self):
        self.assertEqual(features([100, 5, 6, 3], [200, 55, 16, 33]), [.5, .1, .3])
        self.assertEqual(p99({'requests': 1200, 'tail': list(range(1185, 1201))}), 1188)

    def test_readback_and_range(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            weight(path, 200)
            with self.assertRaises(RuntimeError):
                weight(path, 0)
            self.assertEqual((path / 'cpu.weight').read_text(), '200')

    def test_schedule(self):
        plan = list(schedule())
        self.assertEqual(plan, list(schedule()))
        self.assertEqual([arms for *_, arms in plan[:4]], [['default']] * 4)
        self.assertEqual(len(plan[4:]), 12)
        self.assertEqual(set(Counter((a, b) for _, a, b, _ in plan[4:]).values()), {3})
        for *_, arms in plan[4:]:
            self.assertCountEqual(arms, ARMS)

    def test_training_omits_the_other_wait_from_the_same_block(self):
        x = dict(x=[0, 0, 0], hints=0, shuffled=0)
        held = dict(block=0, y=90, **x)
        data = [held, held, *[dict(block=i, y=i, **x) for i in range(1, 4)]]
        for name in ('os', 'hints', 'shuffled'):
            self.assertEqual(predict(data, held, name), 2)


class ArchiveTests(unittest.TestCase):
    def test_recompute_both_architectures(self):
        for arch in ('x86_64', 'aarch64'):
            with self.subTest(arch=arch):
                path = Path('benchmark') / f'weights-1-{arch}.json'
                bundle = json.loads(path.read_text())
                self.assertEqual(bundle['meta']['arch'], arch)
                self.assertEqual(len(set(bundle['meta']['cpus'])), 3)
                self.assertEqual(summarize(bundle), bundle['summary'])
                row = bundle['rows'][0]
                original = row['trace']
                row['trace'] = original[:row['events'][1]+2]
                with self.assertRaisesRegex(RuntimeError, 'incomplete observation'):
                    partition(bundle)
                row['trace'] = original
                original[0][5] = 50
                with self.assertRaisesRegex(RuntimeError, 'weight decision mismatch'):
                    partition(bundle)
                original[0][5] = 100
                bundle['rows'].pop()
                with self.assertRaisesRegex(RuntimeError, 'missing or reordered'):
                    partition(bundle)
