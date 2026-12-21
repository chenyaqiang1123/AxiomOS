import json
import unittest

from benchmark.build_density import ARMS, Cache, schedule
from benchmark.density_results import ROOT, load, report, validate


def access(cache, key, size, cost):
    if cache.lookup(key) is None:
        cache.insert(key, bytes(size), cost)


class DensityTests(unittest.TestCase):
    def test_same_request_history_different_retention(self):
        for arm, expected in [('freq', {'a', 'b'}), ('cost', {'c'}), ('lru', {'c'})]:
            c = Cache(arm, 4)
            for k in 'abab':
                access(c, k, 2, 10)
            access(c, 'c', 4, 100)
            self.assertEqual(set(c.items), expected)
            self.assertEqual(c.used, 4)

    def test_tie_and_history_after_eviction(self):
        c = Cache('cost', 2)
        access(c, 'a', 2, 5)
        access(c, 'b', 2, 5)
        self.assertEqual(set(c.items), {'b'})
        access(c, 'a', 2, 30)
        self.assertEqual(c.first['a'], 5)
        self.assertEqual(c.counts['a'], 2)
        self.assertEqual(set(c.items), {'a'})

    def test_new_key_can_be_rejected(self):
        c = Cache('cost', 2)
        access(c, 'a', 2, 50)
        access(c, 'b', 2, 1)
        self.assertEqual(set(c.items), {'a'})
        self.assertEqual(c.used, 2)

    def test_order(self):
        rows = list(schedule())
        self.assertEqual(len(rows), 32)
        for i in (0, 16):
            for j in range(4):
                self.assertEqual({a for _,a in rows[i+j:i+16:4]}, set(ARMS))
                self.assertEqual({a for _,a in rows[i+4*j:i+4*j+4]}, set(ARMS))

    def test_archive(self):
        for arch in ('x86_64', 'aarch64'):
            data = load(arch)
            path = ROOT/f'density-results-{arch}.json'
            self.assertEqual(report(data), json.loads(path.read_text()))
            row = next(r for r in data['rows'] if r[1] == 'cost')
            first = row[2][0][1][0]
            first[1] += 1
            with self.assertRaisesRegex(ValueError, 'occupancy'):
                validate(data)
            first[1] -= 1
            first[0] = 0
            with self.assertRaisesRegex(ValueError, 'hit'):
                validate(data)
            data['rows'].pop()
            with self.assertRaisesRegex(ValueError, 'blocks'):
                validate(data)
