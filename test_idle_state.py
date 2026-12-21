"""Check waiting policies, causal ordering and archived paired measurements."""
import json
import os
import unittest
from pathlib import Path

from benchmark.idle_state import (BLOCKS, WAITS, ARMS, expected, jitter_schedule,
                                  plan, schedule, trial)
from benchmark.idle_results import check, evaluate, jitter_results, load, metrics


class WaitingTests(unittest.TestCase):
    def test_no_duration_input_to_timer(self):
        self.assertEqual(plan('timer'), 'timer')
        self.assertEqual(plan('hint', True), plan('inverse', True))
        self.assertEqual(plan('hint', False), 'keep')
        for args in [('hint', None), ('hint', 1), ('timer', False), ('other', True)]:
            with self.assertRaises(RuntimeError):
                plan(*args)

    def test_pairing(self):
        seq = list(schedule())
        self.assertEqual(len(seq), BLOCKS * len(WAITS) * len(ARMS))
        self.assertEqual(len(set(seq)), len(seq))
        jitter = list(jitter_schedule())
        self.assertEqual(len(jitter), 240)
        for b in range(12):
            wrong = [s for i, s, w, a, bit in jitter
                     if i == b and a == 'hint' and bit != (w > 50000)]
            self.assertEqual(len(wrong), 1)
            self.assertEqual(wrong[0] >= 5, bool(b % 2))

    def test_integrity(self):
        data = load('x86_64')
        row = next(r for r in data['rows'] if r['arm'] == 'drop')
        self.assertEqual(metrics(row)[2], row['peer_tail'][1]/1000)
        for key, bad in [('gone', None), ('anon', [0]), ('count', 340),
                         ('peer_tail', [8, 6, 4, 2, 1]), ('cpu', -1),
                         ('began', 2), ('admitted', 0)]:
            with self.assertRaises(RuntimeError):
                check(dict(row, **{key: bad}))
        with self.assertRaises(RuntimeError):
            evaluate(dict(data, rows=data['rows'][:-1]))
        with self.assertRaises(RuntimeError):
            evaluate(dict(data, meta=dict(data['meta'], digest='bad')))

    def test_reject_changed_bit(self):
        data = load('aarch64', True)
        row = next(r for r in data['rows'] if r['arm'] == 'hint')
        row['bit'] = not row['bit']
        with self.assertRaises(RuntimeError):
            jitter_results(data)

    def test_archives(self):
        for arch in ['x86_64', 'aarch64']:
            for name, func in [('idle', evaluate), ('jitter', jitter_results)]:
                data = load(arch, name == 'jitter')
                self.assertEqual(data['meta']['digest'], expected())
                path = Path(__file__).parent / 'benchmark' / f'{name}-results-{arch}.json'
                self.assertEqual(func(data), json.loads(path.read_text()))

    @unittest.skipUnless(hasattr(os, 'sched_getaffinity') and
                         Path('/proc/self/smaps_rollup').exists(), 'needs Linux procfs')
    def test_disposable_pause_and_regeneration(self):
        core = min(os.sched_getaffinity(0))
        for arm in ('pause', 'drop'):
            row = trial(core, 0, WAITS[0], arm)
            check(row)
            self.assertEqual(row['began'] is None, arm == 'pause')
