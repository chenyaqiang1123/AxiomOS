"""Validate treatment isolation, decision boundaries and offline evidence."""
from collections import Counter
from itertools import permutations
import json
from pathlib import Path
import unittest

from benchmark.range_hints import ARMS, CAP, FIELDS, q, release, schedule
from benchmark.range_results import allowance, evaluate, load, replay


class RangeTests(unittest.TestCase):
    def test_matched_work_and_positions(self):
        rows = list(schedule())
        self.assertEqual(len(rows), 120)
        self.assertEqual({r[1] for r in rows[::6]}, {'initial'})
        for k in range(1, 6):
            self.assertEqual(Counter(r[1] for r in rows[k::6]), {a: 4 for a in ARMS})
        pairs = Counter((r[1], rows[i+1][1]) for i, r in enumerate(rows) if 1 <= i%6 < 5)
        self.assertEqual(pairs, {pair: 4 for pair in permutations(ARMS, 2)})
        seen = Counter()
        for i in range(0, len(rows), 6):
            group = rows[i:i+6]
            for b, arm, order, sizes, hints in group:
                self.assertEqual((b, order, sizes), (i//6, group[0][2], group[0][3]))
                if arm == 'shuffled':
                    self.assertEqual(sorted(hints), list(q.RANGES))
                    self.assertTrue(all(a != h for a, h in zip(sizes, hints)))
                    seen.update(zip(sizes, hints))
                else:
                    self.assertEqual(hints, sizes if arm == 'exact' else [])
        self.assertEqual(seen, {p: 4 for p in permutations(q.RANGES, 2)})

    def test_memory_boundaries_and_fixed_slots(self):
        for arm in (*ARMS, 'initial'):
            for k in range(1, 7):
                pending = set(range(k, q.N))
                hints = q.RANGES if arm in ('exact', 'shuffled') else ()
                remaining = [hints[j] if hints else 0 for j in pending]
                for issued in range(k):
                    for active in range(issued+1):
                        limit = CAP*q.MIB - (sum(remaining)+(active+1)*q.ROWS)*4096
                        for current in (limit-1, limit, limit+1, 150*q.MIB, CAP*q.MIB):
                            self.assertEqual(
                                release(arm, current, remaining, active, issued, k-issued),
                                allowance(arm, current, pending, hints, issued, active, k-issued))
        self.assertEqual(release('one', 1, [0], 0, 1, 2), 0)
        self.assertEqual(release('zero', 1, [], 0, 0, 6), 6)

    def test_independent_replay(self):
        for arch in ('x86_64', 'aarch64'):
            bundle = load(arch)
            path = Path(__file__).parent/'benchmark'/f'range-results-{arch}.json'
            self.assertEqual(evaluate(bundle), json.loads(path.read_text()))
            shuffled = next(r for r in bundle['rows'] if r[1] == 'shuffled')
            shuffled[4] = shuffled[3]
            with self.assertRaises(RuntimeError):
                evaluate(bundle)

    def test_invalid_evidence(self):
        raw = load('x86_64')
        row = dict(zip(FIELDS, raw['rows'][0]))
        for changes in [dict(count=row['count']-1), dict(decisions=[]), dict(tail=[]),
                        dict(warm=[0]*8), dict(end=[0, 0, 0, 1, 0, 0, 0, 0])]:
            with self.assertRaises(RuntimeError):
                replay(dict(row, **changes))
        row['decisions'][0][3] += 1
        with self.assertRaises(RuntimeError):
            replay(row)
