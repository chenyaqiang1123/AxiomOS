import errno
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from axiom_core import Lifecycle, Observe, exit_watch, supervise, wait_events
from benchmark.exit_watch import summary


def has_pidfd():
    try:
        os.close(os.pidfd_open(os.getpid()))
        return True
    except (AttributeError, OSError):
        return False


class WatchTests(unittest.TestCase):
    def launch(self, source, mode='auto'):
        records = []
        rc = supervise([sys.executable, '-I', '-S', '-c', source], Observe(),
                       records.append, lambda *_: None, exit_mode=mode)
        return rc, [r['phase'] for r in records]

    def test_compatibility(self):
        for error in [errno.ENOSYS, errno.EPERM, errno.EACCES, errno.ENODEV, errno.EOPNOTSUPP]:
            with self.subTest(errno=error), patch.object(
                    os, 'pidfd_open', side_effect=OSError(error, 'test'), create=True):
                self.assertEqual(self.launch('raise SystemExit(7)'), (7, ['plan', 'failed']))
        with patch.object(os, 'pidfd_open', None, create=True):
            self.assertEqual(self.launch('pass'), (0, ['plan', 'done']))

    def test_exit_code_after_early_pipe_close(self):
        source = """import os,time
os.close(int(os.environ['AXIOM_EVENT_FD']))
time.sleep(.015)
raise SystemExit(3)"""
        for mode in ('auto', 'poll'):
            with self.subTest(mode=mode):
                self.assertEqual(self.launch(source, mode), (3, ['plan', 'failed']))

    def test_no_command_on_unexpected_error_or_strict_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            marker = Path(directory) / 'ran'
            for mode, code in [('auto', errno.EMFILE), ('pidfd', errno.ENOSYS)]:
                with self.subTest(mode=mode), patch.object(
                        os, 'pidfd_open', side_effect=OSError(code, 'test'), create=True):
                    with self.assertRaises(OSError) as raised:
                        self.launch(f'open({str(marker)!r},"w").close()', mode)
                    self.assertEqual(raised.exception.errno, code)
                    self.assertFalse(marker.exists())

    def test_poll_never_opens_watch(self):
        with patch.object(os, 'pidfd_open', side_effect=AssertionError, create=True):
            self.assertEqual(self.launch('pass', 'poll'), (0, ['plan', 'done']))

    def test_invalid_mode(self):
        with self.assertRaises(ValueError):
            self.launch('pass', 'invalid')

    @unittest.skipUnless(has_pidfd(), 'requires pidfd_open')
    def test_live_second_writer_and_descriptor_cleanup(self):
        r, w = os.pipe()
        try:
            # A separate writer holds the channel open until this test releases it.
            holder = subprocess.Popen([sys.executable, '-I', '-S', '-c',
                'import os,select; select.select([0],[],[],3)'], stdin=subprocess.PIPE, pass_fds=(w,))
            try:
                with subprocess.Popen([sys.executable, '-I', '-S', '-c',
                        'import os; os.read(0,1)'], stdin=subprocess.PIPE, pass_fds=(w,)) as proc:
                    os.close(w)
                    w = None
                    with exit_watch(proc, r) as watch:
                        fd = watch[1]
                        self.assertIsNotNone(fd)
                        proc.stdin.close()
                        ready = watch[0].select(2)
                        self.assertEqual([key.fd for key, _ in ready], [fd])
                        task = Lifecycle(Observe(), self.fail)
                        self.assertEqual(wait_events(proc, r, watch, task, self.fail), 0)
                        self.assertIsNone(holder.poll())
                    with self.assertRaises(OSError) as closed:
                        os.fstat(fd)
                    self.assertEqual(closed.exception.errno, errno.EBADF)
            finally:
                holder.stdin.close()
                holder.wait(timeout=5)
        finally:
            os.close(r)
            if w is not None:
                os.close(w)

    @unittest.skipUnless(has_pidfd(), 'requires pidfd_open')
    def test_pidfd_active_events(self):
        rc, phases = self.launch("""import os, time
os.write(int(os.environ['AXIOM_EVENT_FD']), b'{"phase":"compile"}\\n')
time.sleep(.15)""", 'pidfd')
        self.assertEqual((rc, phases), (0, ['plan', 'compile', 'done']))

    def test_record(self):
        data = json.loads(Path('benchmark/exit-watch-1.json').read_text())
        self.assertEqual(len(data['blocks']), 32)
        self.assertEqual(summary(data['blocks']), data['summary'])
