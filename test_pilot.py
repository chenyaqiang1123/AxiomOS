import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from benchmark.pilot import summarize
from deploy.build import build
from runtime import Observe, run


class PilotTests(unittest.TestCase):
    def test_no_affinity_write(self):
        events = []
        with patch('os.sched_setaffinity', side_effect=AssertionError):
            self.assertEqual(run([sys.executable, '-c', 'pass'], Observe(), events.append), 0)
        self.assertEqual([e['phase'] for e in events], ['plan', 'done'])
        self.assertTrue(all(e['applied'] == {} for e in events))

    def test_recorded_summary(self):
        data = json.loads(Path('benchmark/pilot-1.json').read_text())
        self.assertEqual(len(data['blocks_ns']), 24)
        for key, value in summarize(data['blocks_ns']).items():
            self.assertEqual(data[key], value)

    def test_package(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / 'observe.pyz'
            self.assertEqual(build(target), build(Path(directory) / 'copy.pyz'))
            with self.assertRaises(FileExistsError):
                build(target)
            args = [sys.executable, '-I', str(target)]
            result = subprocess.run([*args, '--backend', 'affinity', '--', 'true'],
                                    cwd=directory, capture_output=True, timeout=5)
            self.assertNotEqual(result.returncode, 0)
            for code in (0, 7):
                child = """import os,sys,time
os.write(int(os.environ['AXIOM_EVENT_FD']), b'{"phase":"wait"}\\n')
time.sleep(.15)
sys.exit(int(sys.argv[1]) if len(os.sched_getaffinity(0)) == int(sys.argv[2]) else 11)
"""
                result = subprocess.run([*args, '--', sys.executable, '-I', '-c',
                                         child, str(code), str(len(os.sched_getaffinity(0)))],
                                        cwd=directory, capture_output=True, timeout=5)
                if os.geteuid() == 0:
                    self.assertIn(b'unprivileged', result.stderr)
                    self.assertNotEqual(result.returncode, 0)
                    continue
                self.assertEqual(result.returncode, code, result.stderr)
                events = [json.loads(line) for line in result.stdout.splitlines()]
                self.assertEqual([e['phase'] for e in events],
                                 ['plan', 'wait', 'failed' if code else 'done'])
                self.assertTrue(all(e['backend'] == 'Observe' and not e['applied']
                                    for e in events))
