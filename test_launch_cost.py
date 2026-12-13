import errno
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from axiom_core import supervise
from benchmark.launch_cost import ARMS, compile_gate, summary, trial
from lifecycle import Mock
from runtime import observe_command


class GateTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.gate = Path(folder.name) / 'gate'
        self.log = self.gate.with_name('run.jsonl')
        self.marker = self.gate.with_name('marker')
        compile_gate(self.gate)
        self.cmd = [sys.executable, '-c', f'open({str(self.marker)!r}, "w").close()']

    def test_eof_or_bad_token(self):
        for token in [b'', b'?']:
            result = subprocess.run([self.gate, '0', *self.cmd], input=token, timeout=5)
            self.assertEqual(result.returncode, 125)
            self.assertFalse(self.marker.exists())

    def test_initial_failure_prevents_exec(self):
        with patch('os.pidfd_open', side_effect=OSError(errno.EMFILE, 'test'), create=True):
            with self.assertRaises(OSError):
                observe_command(self.cmd, self.log, native_gate=self.gate)
        self.assertFalse(self.marker.exists())

    def test_gate_keeps_control_admission_before_exec(self):
        records = []
        from lifecycle import POLICIES
        class Guard(Mock):
            def attach(inner, pid):
                self.assertFalse(self.marker.exists())
            def apply(inner, policy):
                self.assertFalse(self.marker.exists())
                return super().apply(policy)
        self.assertEqual(supervise(self.cmd, Guard(), records.append, lambda *_: None,
                                   POLICIES, native_gate=self.gate), 0)
        self.assertTrue(self.marker.exists())
        self.assertEqual(records[0]['sample_scope'], 'pre_exec')
        self.assertEqual(records[0]['applied']['cpu.weight'], '100')

    def test_refuse_relative_commands(self):
        with self.assertRaises(ValueError):
            observe_command(['true'], self.log, native_gate=self.gate)
        with self.assertRaises(ValueError):
            observe_command(self.cmd, None)
        self.assertFalse(self.marker.exists())

    def test_signal_and_burst(self):
        cmd = [sys.executable, '-c', '''from runtime import notify
import os, signal
for _ in range(32):
    notify("wait", hints={"version": 1, "dependency": "local_child"})
os.kill(os.getpid(), signal.SIGTERM)''']
        self.assertEqual(observe_command(cmd, self.log, native_gate=self.gate), -signal.SIGTERM)
        records = [json.loads(line) for line in self.log.read_text().splitlines()]
        self.assertEqual(records[-1]['stream']['received'], 32)
        self.assertEqual(records[-1]['phase'], 'failed')
        self.assertTrue(all(not r['applied'] for r in records))
        with self.assertRaises(FileExistsError):
            observe_command(self.cmd, self.log, native_gate=self.gate)
        self.assertFalse(self.marker.exists())

    def test_all_arms(self):
        for name in ARMS:
            with self.subTest(name=name):
                self.assertGreater(trial(name, self.gate)['elapsed_ns'], 0)


class ArchivedCosts(unittest.TestCase):
    def test_recompute(self):
        data = json.loads(Path('benchmark/launch-cost-1.json').read_text())
        rows = data['blocks']
        self.assertEqual(len(rows), 32)
        for row in rows:
            self.assertEqual(set(row), set(ARMS))
            for name, run in row.items():
                self.assertGreater(run['elapsed_ns'], 0)
                if name != 'direct':
                    self.assertLessEqual(run['sampled'] + run['late'], data['events'])
        self.assertEqual(summary(rows), data['summary'])

    def test_recompute_builds(self):
        data = json.loads(Path('benchmark/build-cost-1.json').read_text())
        self.assertEqual(len(data['blocks']), 12)
        self.assertEqual(data['events'], 10)
        self.assertEqual(summary(data['blocks']), data['summary'])
