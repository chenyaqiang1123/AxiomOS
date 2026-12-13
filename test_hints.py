import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from axiom_core import Frames, notify, validate_hints
from deploy.build import build

LOCAL = dict(version=1, dependency='local_child', local_compute_expected=True,
             latency_sensitive=False, concurrency_hint=2)
REMOTE = dict(version=1, dependency='remote_service', local_compute_expected=False)


class HintTests(unittest.TestCase):
    def test_sender_and_receiver(self):
        with patch.dict(os.environ, {'AXIOM_EVENT_FD': '4'}), patch('os.write') as write:
            notify('wait', hints=LOCAL)
            notify('wait')
            data = b''.join(call.args[1] for call in write.call_args_list)
        self.assertEqual(list(Frames(self.fail).feed(data)), [('wait', LOCAL), ('wait', None)])

    def test_invalid_hint_is_one_rejection(self):
        bad = [None, [], {}, {'version': 1}, dict(LOCAL, version=True),
               dict(LOCAL, dependency='unsupported'), dict(LOCAL, concurrency_hint=True),
               dict(LOCAL, concurrency_hint=-1), dict(LOCAL, concurrency_hint=65536),
               dict(LOCAL, local_compute_expected=1), dict(LOCAL, latency_sensitive=0),
               dict(LOCAL, cpu_weight=999)]
        rejects = []
        parser = Frames(rejects.append)
        for hints in bad:
            with self.assertRaises(ValueError):
                validate_hints(hints)
            line = json.dumps(dict(phase='wait', hints=hints)).encode() + b'\n'
            self.assertEqual(list(parser.feed(line)), [])
        self.assertEqual(len(rejects), len(bad))
        self.assertEqual(list(parser.feed(b'{"phase":"test"}\n')), [('test', None)])

    def test_same_policy_for_different_hints(self):
        child = f"""from runtime import notify
import time
for hint in [{LOCAL!r}, {REMOTE!r}]:
    notify('wait', hints=hint)
    time.sleep(.1)"""
        data = subprocess.check_output([sys.executable, 'runtime.py', '--backend', 'mock',
                                       '--', sys.executable, '-c', child], timeout=8)
        rows = [json.loads(line) for line in data.splitlines()][1:-1]
        self.assertEqual([r['hints'] for r in rows], [LOCAL, REMOTE])
        self.assertTrue(rows[0]['applied'])
        self.assertEqual(rows[0]['applied'], rows[1]['applied'])

    @unittest.skipIf(os.geteuid() == 0, 'unprivileged package required')
    def test_packaged_observer_preserves_hints_on_burst(self):
        with tempfile.TemporaryDirectory() as temp:
            package = Path(temp)/'observe.pyz'
            build(package)
            data = subprocess.check_output([sys.executable, '-I', str(package), '--',
                    sys.executable, '-c', f"""from runtime import notify
import os
for _ in range(32):
    notify('wait', hints={LOCAL!r})
os._exit(0)"""], timeout=10)
        rows = list(map(json.loads, data.splitlines()))
        self.assertEqual([r['hints'] for r in rows[1:-1]], [LOCAL]*32)
        self.assertTrue(all(not r['applied'] for r in rows))
        self.assertEqual(rows[-1]['stream']['received'], 32)
