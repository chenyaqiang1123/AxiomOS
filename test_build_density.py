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


class SelectionTests(unittest.TestCase):
    def test_rollback_preserves_old_set(self):
        from benchmark.build_density import Admission
        for c, expected in ((Cache('cost', 5), {'a'}),
                            (Admission('rollback_cost', 5), {'a', 'b'})):
            access(c, 'a', 3, 90)
            access(c, 'b', 2, 2)
            access(c, 'c', 4, 20)
            self.assertEqual(set(c.items), expected)
            self.assertEqual(c.used, sum(map(len, c.items.values())))

    def test_subset_compares_total_saved_work(self):
        from benchmark.build_density import Admission
        for name, expected in [('subset_cost', {'c'}), ('subset_freq', {'a', 'b'})]:
            c = Admission(name, 6)
            access(c, 'a', 2, 5)
            access(c, 'b', 2, 5)
            access(c, 'c', 6, 11)
            self.assertEqual(set(c.items), expected)
        c = Admission('subset_freq', 2)
        access(c, 'a', 2, 1)
        access(c, 'b', 2, 1)
        self.assertEqual(set(c.items), {'b'})

    def test_followup_archive(self):
        from benchmark.density_results import replay_rollback
        for arch, expected in [('x86_64', 73), ('aarch64', 34)]:
            self.assertEqual(replay_rollback(load(arch)), {'freq': 160, 'cost': expected})
            path = ROOT/f'density-results-2-{arch}.json'
            data = load(arch, True)
            self.assertEqual(report(data, True), json.loads(path.read_text()))
            data['meta']['budget'] += 1
            with self.assertRaisesRegex(ValueError, 'budget'):
                validate(data, True)
