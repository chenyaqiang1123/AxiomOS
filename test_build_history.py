import json
import unittest

from benchmark.build_history import ARMS, History, UNITS, schedule
from benchmark.history_results import ROOT, compare, expand, load, report, replay


def visit(cache, key, size):
    if cache.lookup(key) is None:
        cache.insert(key, bytes(size), 100)


class VersionHistoryTests(unittest.TestCase):
    def test_old_key_can_return(self):
        for arm in ARMS:
            c = History(arm, 128)
            for v in ('old', 'new'):
                visit(c, v, 8)
                for u in UNITS[1:]:
                    visit(c, u, 1)
            self.assertEqual(c.released, int(arm.startswith('retire')))
            self.assertEqual(c.lookup('old') is None, arm.startswith('retire'))
            self.assertEqual(c.used, sum(map(len, c.items.values())))
            self.assertEqual(c.counts['old'], 2)

    def test_retirement_precedes_rejection(self):
        c = History('retire_freq', 10)
        visit(c, 'old', 2)
        for u in UNITS[1:]:
            visit(c, u, 1)
        visit(c, 'huge', 100)
        self.assertEqual(c.used, 7)
        self.assertEqual(c.released, 1)
        self.assertEqual(set(c.items), set(UNITS[1:]))

    def test_balanced_orders(self):
        order = list(schedule())
        self.assertEqual(len(order), 16)
        for pos in range(4):
            self.assertEqual({a for _,a in order[pos::4]}, set(ARMS))
            self.assertEqual({a for b,a in order if b == pos}, set(ARMS))

    def test_threshold_and_sign(self):
        base = [{'ms': 100}]*4
        good = [{'ms': 90}]*4
        self.assertTrue(compare(good, base)['passes'])
        self.assertFalse(compare([{'ms': 50}]+base[1:], base)['passes'])
        self.assertFalse(compare([{'ms': 91}]*4, base)['passes'])

    def test_published_runs(self):
        histories = []
        for arch in ('x86_64', 'aarch64'):
            refs, rows = load(arch)
            history = [r[0] for r in expand(refs)]
            self.assertEqual(history[0], '273bd189aea5e726aa6c427857c86bc3c850ea9b')
            self.assertEqual(refs['meta']['run'], '50718096934')
            self.assertEqual(refs['meta']['sha'], '057b2212f32c2755f2d3642c87c0117aa232d8a4')
            histories.append(history)
            expected = json.loads((ROOT/f'history-results-{arch}.json').read_text())
            self.assertEqual(report(refs, rows), expected)
            with self.assertRaisesRegex(ValueError, 'incomplete'):
                replay(refs, rows[:-1])
            rows[0][5][0][0] = 0
            with self.assertRaisesRegex(ValueError, 'bad hit'):
                replay(refs, rows)
            refs['history'][0][1][0] = -1
            with self.assertRaisesRegex(ValueError, 'dictionary index'):
                replay(refs, rows)
        self.assertEqual(*histories)

    def test_recorded_occupancy(self):
        refs, rows = load('aarch64')
        rows[0][4] += 1
        with self.assertRaisesRegex(ValueError, 'retirement'):
            replay(refs, rows)
        rows[0][4] -= 1
        rows[0][5][0][1] += 1
        with self.assertRaisesRegex(ValueError, 'occupancy'):
            replay(refs, rows)
