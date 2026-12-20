"""No Docker, cgroup writes or privileges needed for replay."""
import json
from pathlib import Path
import unittest

from benchmark.query_admission import MIB, ROWS, admit, expected, series
from benchmark.query_results import evaluate, load, replay


class QueryTests(unittest.TestCase):
    def test_free_space_and_reservations(self):
        pending = [1024, 2048]
        self.assertTrue(admit('free', 208, 184*MIB, pending, 0))
        self.assertFalse(admit('free', 208, 184*MIB+1, pending, 0))
        self.assertFalse(admit('reserve', 208, 184*MIB, pending, 0))
        self.assertTrue(admit('reserve', 208, 172*MIB, pending, 0))
        self.assertFalse(admit('reserve', 208, 172*MIB, pending, 1))
        self.assertTrue(admit('eager', 208, 208*MIB, pending, 2))
        self.assertFalse(admit('barrier', 384, 140*MIB, pending, 0))
        for arm in ('reserve', 'free', 'barrier'):
            self.assertTrue(admit(arm, 208, 208*MIB, [], 2))

    def test_values(self):
        data = series()
        self.assertEqual(len(data), ROWS)
        self.assertEqual(expected(data)[ROWS], (6144, 111030882, 70406))

    def test_replay(self):
        for arch in ('x86_64', 'aarch64'):
            raw = load(arch)
            path = Path(__file__).parent / 'benchmark' / f'query-results-{arch}.json'
            self.assertEqual(evaluate(raw), json.loads(path.read_text()))
            with self.assertRaises(RuntimeError):
                evaluate(dict(raw, rows=raw['rows'][:-1]))
            raw['meta']['answers']['6144'][1] += 1
            with self.assertRaises(RuntimeError):
                evaluate(raw)

    def test_invalid_controls(self):
        row = load('x86_64')['rows'][0]
        for override in (dict(count=row['count']-1), dict(tail=[]), dict(decisions=[]),
                         dict(cold=[0, 0, 0, 1, 0, 0, 0, 0])):
            with self.assertRaises(RuntimeError):
                replay(dict(row, **override))
        row['decisions'][0][3] += 1
        with self.assertRaises(RuntimeError):
            replay(row)

    def test_balanced_sequence(self):
        from collections import Counter
        from itertools import permutations
        from benchmark.query_admission import balanced, ARMS
        rows = list(balanced())
        self.assertEqual(len(rows), 80)
        self.assertEqual({r[2] for r in rows[::5]}, {'eager'})
        for i in range(1, 5):
            self.assertEqual(Counter(r[2] for r in rows[i::5]), {arm: 4 for arm in ARMS})
        pairs = Counter((r[2], rows[i+1][2]) for i, r in enumerate(rows) if i % 5 in (1, 2, 3))
        self.assertEqual(pairs, {pair: 4 for pair in permutations(ARMS, 2)})

    def test_sqlite_ranges(self):
        import sqlite3
        data = series()
        db = sqlite3.connect(':memory:')
        try:
            db.execute('CREATE TABLE events(us INTEGER NOT NULL)')
            db.executemany('INSERT INTO events VALUES(?)', [(v,) for v in data])
            for n, answer in expected(data).items():
                row = db.execute('SELECT count(*),sum(us),max(us) FROM events WHERE rowid<=?',
                                 (n,)).fetchone()
                self.assertEqual(row, answer)
        finally:
            db.close()

    def test_followup_replay(self):
        for arch in ('x86_64', 'aarch64'):
            raw = load(arch, True)
            path = Path(__file__).parent / 'benchmark' / f'query-balanced-results-{arch}.json'
            self.assertEqual(evaluate(raw, True), json.loads(path.read_text()))
            raw['rows'][0]['arm'] = 'reserve'
            with self.assertRaises(RuntimeError):
                evaluate(raw, True)
