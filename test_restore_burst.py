"""Check recovery scheduling locally, with no elevated privileges or Docker."""
from contextlib import ExitStack
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from benchmark.burst_results import evaluate, load, measure, replication, verify_dispatch
from benchmark.burst_scope import paths, N
from benchmark.restore_burst import (BLOCKS, CAPS, POLICIES, clock, dispatch,
                                     read, schedule, send)


class BurstTests(unittest.TestCase):
    def test_slice_ownership(self):
        name = 'axiomwave' + 'c'*32 + '.slice'
        ids = [str(i)*64 for i in range(N)]
        root, children = paths(name, ids)
        self.assertEqual(len(children), N)
        self.assertTrue(all(p.parent == root for p in children))
        for bad, members in [('system.slice', ids), (name, ids[:2]),
                             (name, ids[:5]+['../']), (name, ids[:5]+[ids[0]])]:
            with self.assertRaises(RuntimeError):
                paths(bad, members)

    def test_same_order_across_conditions(self):
        rows = list(schedule())
        self.assertEqual(len(rows), BLOCKS*len(CAPS)*len(POLICIES))
        for i in range(BLOCKS):
            self.assertEqual(len({tuple(r[3]) for r in rows if r[0] == i}), 1)
            self.assertEqual({(r[1], r[2]) for r in rows if r[0] == i},
                             {(c, a) for c in CAPS for a in POLICIES})

    def test_live_unprivileged_dispatch(self):
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            path = Path(folder) / 'worker'
            src = Path(__file__).parent / 'benchmark' / 'box_worker.c'
            subprocess.run(['cc', '-std=c11', '-O2', '-Wall', '-Werror',
                            str(src.resolve()), '-o', str(path)], check=True)
            apps = []
            for _ in range(N):
                app = stack.enter_context(subprocess.Popen(
                    [str(path)], cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE))
                stack.callback(app.kill)
                self.assertEqual(len(read(app).split()), 2)
                apps.append(app)
            for arm in POLICIES:
                order = list(reversed(range(N)))
                scans = dispatch(apps, order, arm, clock())
                verify_dispatch(dict(arm=arm, scans=scans, thaw=0, order=order))
            for app in apps:
                send(app, b'q')
                self.assertEqual(app.wait(timeout=4), 0)

    def test_cap_and_phase_validation(self):
        wave = next(r for r in load('aarch64')['rows'] if r['arm'] == 'hot_two')
        with self.assertRaises(RuntimeError):
            measure(dict(wave, cold=[0, 0, 0, 100, 0, 0, 0, 0]))
        with self.assertRaises(RuntimeError):
            measure(dict(wave, tail=[1]))
        broken = [list(s) for s in wave['scans']]
        for s in broken:
            s[0] = wave['thaw']
        with self.assertRaises(RuntimeError):
            verify_dispatch(dict(wave, scans=broken))
        first = wave['order'][0]
        broken = [list(s) for s in wave['scans']]
        broken[first][5] = wave['thaw']
        with self.assertRaises(RuntimeError):
            verify_dispatch(dict(wave, scans=broken))

    def test_crossover_replay_and_condition_integrity(self):
        for arch in ('x86_64', 'aarch64'):
            bundle = load(arch, True)
            path = Path(__file__).parent / 'benchmark' / f'burst-cross-results-{arch}.json'
            self.assertEqual(replication(bundle), json.loads(path.read_text()))
            bundle['rows'][0]['width'] = 3
            with self.assertRaises(RuntimeError):
                replication(bundle)

    def test_archive_replay(self):
        for arch in ('x86_64', 'aarch64'):
            bundle = load(arch)
            path = Path(__file__).parent / 'benchmark' / f'burst-results-{arch}.json'
            self.assertEqual(evaluate(bundle), json.loads(path.read_text()))
            with self.assertRaises(RuntimeError):
                evaluate(dict(bundle, rows=bundle['rows'][:-1]))
