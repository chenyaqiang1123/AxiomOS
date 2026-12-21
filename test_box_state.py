"""No Docker daemon, privileged access or network required for PR checks."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from benchmark.box_control import scope
from benchmark.box_results import evaluate, load, validate
from benchmark.box_state import ARMS, BLOCKS, FULL, HOT, schedule


class ContainerTests(unittest.TestCase):
    def test_private_scope(self):
        cid = 'a' * 64
        location = '/system.slice/docker-' + cid + '.scope'
        self.assertEqual(scope(cid, '0::' + location + '\n'), Path('/sys/fs/cgroup' + location))
        for line in ['0::/', '0::' + location + '/other', '0::/system.slice',
                     '0::' + location.replace(cid, 'b' * 64)]:
            with self.assertRaises(RuntimeError):
                scope(cid, line)
        with self.assertRaises(RuntimeError):
            scope('../', '0::/system.slice/docker-../.scope')

    def test_static_data_and_bad_operation(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(__file__).parent / 'benchmark' / 'box_worker.c'
            subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror',
                            '-O2', src.resolve(), '-o', 'worker'], cwd=tmp, check=True)
            out = subprocess.check_output(['./worker'], cwd=tmp, input=b'hfmq', timeout=15)
            lines = out.splitlines()
            self.assertEqual(len(lines), 4)
            self.assertEqual(list(map(int, lines[3].split()[:3])), [FULL, FULL, 2*HOT])
            self.assertEqual([int(line.split()[0]) for line in lines[1:3]], [2*HOT, 2*FULL])
            self.assertFalse((Path(tmp) / 'payload').exists())
            bad = subprocess.run(['./worker'], cwd=tmp, input=b'!', timeout=15,
                                 stdout=subprocess.DEVNULL)
            self.assertEqual(bad.returncode, 5)

    def test_pairing(self):
        order = list(schedule())
        self.assertEqual(len(order), BLOCKS * len(ARMS))
        self.assertEqual(len(set(order)), len(order))

    def test_reject_incomplete_or_impossible_trial(self):
        data = load('x86_64')
        early = next(r for r in data['rows'] if r['arm'] == 'early_hot')
        for k, v in [('count', 0), ('pre', []), ('reply', 1),
                     ('aid', 3), ('freeze', 0), ('status', 42)]:
            with self.assertRaises(RuntimeError):
                validate(dict(early, **{k: v}))
        with self.assertRaises(RuntimeError):
            evaluate(dict(data, rows=data['rows'][1:]))

    def test_staged_bounds(self):
        data = load('aarch64', True)
        staged = next(r for r in data['rows'] if r['arm'] == 'stage_wrong')
        for key, bad in [('rest_bytes', 0), ('rest_us', -1), ('resident', [0, FULL+1])]:
            with self.assertRaises(RuntimeError):
                validate(dict(staged, **{key: bad}), True)

    def test_staged_replay(self):
        for arch in ('x86_64', 'aarch64'):
            raw = load(arch, True)
            self.assertEqual(raw['meta']['arch'], arch)
            path = Path(__file__).parent / 'benchmark' / f'box-staged-results-{arch}.json'
            self.assertEqual(evaluate(raw, True), json.loads(path.read_text()))

    def test_offline_replay(self):
        for arch in ('x86_64', 'aarch64'):
            raw = load(arch)
            self.assertEqual(raw['meta']['arch'], arch)
            path = Path(__file__).parent / 'benchmark' / f'box-results-{arch}.json'
            self.assertEqual(evaluate(raw), json.loads(path.read_text()))
