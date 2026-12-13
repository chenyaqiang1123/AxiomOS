"""Recompute the contention study and reject broken input without live cgroups."""
from collections import Counter
import json
from pathlib import Path
import unittest

from benchmark.onset import BLOCKS, LOADS, POLICIES, schedule, sizes
from benchmark.onset_results import backlog, decision, metrics, summarize, validate


def archive(arch):
    return json.loads((Path(__file__).parent / 'benchmark' / f'onset-1-{arch}.json').read_text())


class OnsetTests(unittest.TestCase):
    def test_block_balance(self):
        rows = list(schedule())
        self.assertEqual(rows, list(schedule()))
        self.assertEqual(Counter(rows), Counter((b, load, arm) for b in range(BLOCKS)
                                                for load in LOADS for arm in POLICIES))
        self.assertEqual(POLICIES['early'], (200, 200))
        self.assertEqual(POLICIES['late'], (100, 200))

    def test_calibration(self):
        self.assertEqual(sizes(20000), {'20': 30, '80': 120, 'task': 3300})

    def test_ranks_and_time_units(self):
        row = dict(cpu=[10200, 20400], at=51000, end=100000, samples=40, both=20,
                   latency=list(range(1000, 101000, 1000)), queue=list(range(100)),
                   svc_cpu=60000)
        self.assertEqual(metrics(row), dict(task_ms=10, service_ms=20, elapsed_ms=100,
                         p99_ms=99, queue99_ms=.098, both_pct=50, offered_pct=20))

    def test_outstanding_includes_active_request(self):
        row = dict(latency=[6000, 4000, 3000, 1000])
        self.assertEqual(backlog(row, 5999), 2)
        self.assertEqual(backlog(row, 6000), 2)
        self.assertEqual(backlog(row, 7000), 1)
        self.assertEqual(backlog(row, 10000), 0)

    def test_decision_boundaries(self):
        stats = dict(task_ms=[4, 2, 6], elapsed_ms=[-5, -6, -1], p99_ms=[1, 0, 3])
        self.assertEqual(decision(stats, [2, 1, 3]), dict(transfer=False, advance=True))
        stats['task_ms'][1] = 2.1
        stats['p99_ms'][2] = 3.1
        self.assertEqual(decision(stats, [2, 1, 3]), dict(transfer=True, advance=False))
        stats['p99_ms'][2] = 3
        stats['elapsed_ms'][2] = 0
        self.assertEqual(decision(stats, [2, 0, 3]), dict(transfer=False, advance=False))

    def test_reject_partial_and_invalid_runs(self):
        b = archive('x86_64')
        for key, value in [('samples', 0), ('both', 50), ('weights', [1, 2]),
                           ('queue', []), ('latency', [-1] * 100), ('at', 1)]:
            with self.subTest(key=key):
                row = b['rows'][0]
                original = row[key]
                row[key] = value
                with self.assertRaises(RuntimeError):
                    validate(b)
                row[key] = original
        b['rows'].pop()
        with self.assertRaisesRegex(RuntimeError, 'incomplete'):
            validate(b)

    def test_recompute(self):
        for arch in ('x86_64', 'aarch64'):
            with self.subTest(arch=arch):
                b = archive(arch)
                self.assertEqual(b['meta']['arch'], arch)
                self.assertEqual(summarize(b), b['summary'])
