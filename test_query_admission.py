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
