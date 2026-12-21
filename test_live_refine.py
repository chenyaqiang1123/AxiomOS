"""Boundaries, fallback, transport and paired evidence. No Docker privileges needed."""
from collections import Counter
import itertools
import json
import os
from pathlib import Path
import unittest

from benchmark.live_refine import (ARMS, CAP, FIELDS, Policy, TIMEOUT_US,
                                   provider, q, schedule)
from benchmark.live_results import evaluate, load, replay


class LiveTests(unittest.TestCase):
    def test_design(self):
        seq = list(schedule())
        self.assertEqual(len(seq), 144)
        self.assertEqual(Counter(min(r[3]) for r in seq[::9]), dict.fromkeys((128,192,224,256),4))
        for i in range(1, 9):
            self.assertEqual(Counter(r[1] for r in seq[i::9]), dict.fromkeys(ARMS, 2))
        pairs = Counter((r[1], seq[i+1][1]) for i, r in enumerate(seq) if 1 <= i%9 < 8)
        self.assertEqual(pairs, dict.fromkeys(itertools.permutations(ARMS, 2), 2))
        for b, arm, order, sizes in seq:
            self.assertEqual((order, sizes), seq[9*b][2:])

    def test_live_round_trip_and_cache(self):
        cpu = min(os.sched_getaffinity(0))
        with provider(list(q.RANGES), 'ask', cpu) as c:
            c.settimeout(2)
            p = Policy('ask', c)
            self.assertEqual(p.initial[2], [2640])
            pending = set(range(1, 6))
            seen = set()
            for current in (157, 157, 152, 172):
                n, steps = p.decide(pending, 0, 1, lambda: (current*q.MIB, 0))
                self.assertEqual(n, int((CAP-current)*256 >= q.ROWS+sum(q.RANGES[1:])))
                for s in steps[:-1]:
                    self.assertNotIn(s[2][0], seen)
                    seen.add(s[2][0])
            self.assertTrue(seen)

    def test_refresh_after_reply(self):
        cpu = min(os.sched_getaffinity(0))
        with provider(list(q.RANGES), 'plain', cpu) as c:
            c.settimeout(2)
            p = Policy('plain', c)
            values = iter([(170*q.MIB, 0), (208*q.MIB, 1)])
            n, trace = p.decide({0, 1}, 0, 1, lambda: next(values))
            self.assertEqual((n, len(trace)), (0, 2))

    def test_timeout_latches_until_last_response(self):
        cpu = min(os.sched_getaffinity(0))
        with provider(list(q.RANGES), 'drop', cpu) as c:
            p = Policy('drop', c)
            n, trace = p.decide(set(range(1,6)), 0, 1, lambda: (157*q.MIB, 0))
            self.assertEqual(n, 0)
            self.assertTrue(p.stopped)
            failure = trace[0][2] if len(trace[0]) == 3 else p.initial
            self.assertEqual(failure[2], [])
            self.assertGreaterEqual(failure[1], TIMEOUT_US)
            self.assertEqual(p.decide({1}, 0, 5, lambda: (140*q.MIB, 0)), (0, [[140*q.MIB,0]]))
            self.assertEqual(p.decide(set(), 0, 6, lambda: (208*q.MIB, 0))[0], 6)

    def test_archive(self):
        for arch in ('x86_64', 'aarch64'):
            raw = load(arch)
            path = Path(__file__).parent/'benchmark'/f'live-results-{arch}.json'
            self.assertEqual(evaluate(raw), json.loads(path.read_text()))
            raw['rows'][0][3][0] += 1
            with self.assertRaises(RuntimeError):
                evaluate(raw)

    def test_corruption(self):
        rows = load('x86_64')['rows']
        r = dict(zip(FIELDS, next(r for r in rows if r[1] == 'ask' and r[8][2])))
        for bad in [dict(cold=[0,0,0,1,0,0,0,0]), dict(decisions=[]), dict(tail=[])]:
            with self.assertRaises(RuntimeError):
                replay(dict(r, **bad))
        r['initial'][2][0] += 1
        with self.assertRaises(RuntimeError):
            replay(r)
