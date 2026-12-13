from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from benchmark.tree_window import advance, check, delegated_root, handshake, read_point


class TreeWindow(unittest.TestCase):
    def test_stat_columns(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            (folder / 'cpu.stat').write_text('usage_usec 1234\nuser_usec 56\n')
            with patch('benchmark.tree_window.open_stat', return_value=['0']*11 + ['1','2','4','8']):
                point = read_point(folder, 42, time.monotonic_ns())
            self.assertEqual(point[1:4], [1234, 3, 12])

    def test_refuse_root_group(self):
        with patch('os.geteuid', return_value=1000), patch.object(Path, 'read_text', return_value='0::/'):
            with self.assertRaises(RuntimeError):
                delegated_root()

    def test_driver_handshake(self):
        with subprocess.Popen([sys.executable, '-m', 'benchmark.tree_window', '--driver'],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
            try:
                for message in (b'ready', b'unreaped', b'reaped'):
                    handshake(proc, message)
                    advance(proc)
                self.assertEqual(proc.wait(timeout=5), 0)
            finally:
                if proc.poll() is None:
                    proc.kill()

    def test_negative_control(self):
        row = dict(start=[0, 1, 0, 0], samples=[[5, 1, 0, 0]],
                   unreaped=[10, 2, 0, 0], reaped=[11, 3, 0, 1])
        with self.assertRaises(RuntimeError):
            check(row)

    def test_delegated_records(self):
        import json
        data = json.loads(Path('benchmark/tree-window-1.json').read_text())
        self.assertEqual([(row['arch'], row['trial']) for row in data['rows']],
                         [(arch, trial) for arch in ('x86_64', 'aarch64') for trial in range(3)])
        for row in data['rows']:
            check(row)
            series = [row['start'], *row['samples'], row['unreaped'], row['reaped']]
            self.assertTrue(all(a[0] < b[0] for a, b in zip(series, series[1:])))
            self.assertTrue(all(p[3] == series[0][3] for p in series[:-1]))

    def test_cleanup_does_not_mask_timeout(self):
        from benchmark.tree_window import cleanup_group
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory)
            primary = TimeoutError('compile stalled')
            with patch.object(Path, 'read_text', side_effect=['populated 1', 'populated 0']), \
                 patch.object(Path, 'write_text') as write, \
                 patch.object(Path, 'rmdir', side_effect=OSError('busy')):
                cleanup_group(target, primary)
                write.assert_called_once_with('1')
                self.assertIn('busy', primary.__notes__[0])
