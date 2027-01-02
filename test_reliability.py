"""Regression cases from the external systems review, including short-lived tasks."""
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

from axiom_core import Frames, Lifecycle, Observe, event_sink, exit_watch, wait_events
from deploy.build import build, ROOT
from lifecycle import Cgroup, POLICIES


def launch(code, *args, program='runtime.py', status=0):
    command = [sys.executable, program]
    if program == 'runtime.py':
        command += ['--backend', 'observe']
    result = subprocess.run([*command, *args, '--', sys.executable, '-c', code],
                            capture_output=True, text=True, timeout=10)
    if result.returncode != status:
        raise AssertionError((result.returncode, result.stderr))
    return result


def records(output):
    return list(map(json.loads, output.splitlines()))


class ReliabilityTests(unittest.TestCase):
    def test_cgroup_allocates_unique_directories(self):
        with tempfile.TemporaryDirectory() as parent:
            groups = []
            try:
                with patch.object(Cgroup, 'read', return_value={'cpu.weight':'100','cpu.max':'max 100000'}):
                    groups.append(Cgroup(parent))
                    groups.append(Cgroup(parent))
                self.assertNotEqual(groups[0].path, groups[1].path)
                for group in groups:
                    self.assertEqual(group.path.parent, Path(parent))
                    self.assertTrue(group.path.name.startswith('axiom-'))
                    self.assertTrue(group.path.is_dir())
            finally:
                for group in groups:
                    group.close()
            for group in groups:
                self.assertFalse(group.path.exists())

    def test_oversize_and_resync(self):
        code = """import os,time
fd = int(os.environ['AXIOM_EVENT_FD'])
os.write(fd, b'x'*1025)
time.sleep(.05)
os.write(fd, b'y'*9000 + b'\\n{"phase":"test"}\\n')
time.sleep(.02)
print('completed')"""
        result = launch(code)
        self.assertIn('completed', result.stderr)
        events = records(result.stdout)
        self.assertEqual([e.get('phase') for e in events], ['plan', None, 'test', 'done'])
        self.assertEqual(events[-1]['stream']['rejected'], 1)

    def test_chunk_and_utf8_boundaries(self):
        rejects = []
        parser = Frames(rejects.append)
        line = b'{"phase":"wait"}'.ljust(1024)
        self.assertEqual(list(parser.feed(line)), [])
        self.assertEqual(list(parser.feed(b'\n\xff\n{"phase":')), [('wait', None)])
        self.assertEqual(list(parser.feed(b'"test"}\npartial')), [('test', None)])
        parser.finish()
        self.assertEqual(rejects, [{'rejected': True}]*2)

    def test_burst_and_signals(self):
        for mode in ('auto', 'poll'):
            events = records(launch("""import os
os.write(int(os.environ['AXIOM_EVENT_FD']), b'{"phase":"test"}\\n'*256)
os._exit(0)""", '--exit-mode', mode).stdout)
            self.assertEqual([r['seq'] for r in events], list(range(1,259)))
            self.assertEqual(events[-1]['stream']['received'], 256)
            self.assertEqual(events[-1]['stream']['drain'], 'eof')
            self.assertGreater(events[-1]['usage']['max_rss_kib'], 0)
            self.assertEqual(events[-1]['returncode'], 0)
            self.assertEqual(sum(e['late'] for e in events), events[-1]['stream']['late'])
        failed = records(launch('import os; os.kill(os.getpid(),15)', status=143).stdout)[-1]
        self.assertEqual(failed['returncode'], -signal.SIGTERM)
        self.assertEqual(failed['phase'], 'failed')

    def test_dead_child_never_applies_or_samples(self):
        r, w = os.pipe()
        try:
            events = []
            class NoWrite:
                def apply(self, policy):
                    raise AssertionError('late policy write')
            with subprocess.Popen([sys.executable, '-c', 'pass']) as proc:
                with exit_watch(proc, r, 'poll') as watch:
                    os.waitid(os.P_PID, proc.pid, os.WEXITED | os.WNOWAIT)
                    os.write(w, b'{"phase":"compile"}\n')
                    result = {}
                    task = Lifecycle(NoWrite(), events.append, POLICIES)
                    self.assertEqual(wait_events(proc, r, watch, task, events.append,
                                                 settlement=result), 0)
                    self.assertTrue(events[0]['late'])
                    self.assertEqual(result['stream']['drain'], 'writer_open')
        finally:
            os.close(r)
            os.close(w)

    def test_lookup_race(self):
        r, w = os.pipe()
        try:
            events = []
            with subprocess.Popen([sys.executable, '-c', 'import os;os.read(0,1)'],
                                  stdin=subprocess.PIPE) as proc:
                class Exiting:
                    def apply(self, policy):
                        proc.stdin.close()
                        os.waitid(os.P_PID, proc.pid, os.WEXITED | os.WNOWAIT)
                        raise ProcessLookupError()
                with exit_watch(proc, r, 'poll') as watch:
                    os.write(w, b'{"phase":"test"}\n')
                    task = Lifecycle(Exiting(), events.append, POLICIES)
                    self.assertEqual(wait_events(proc, r, watch, task, events.append), 0)
                    self.assertEqual(len(events), 1)
                    self.assertTrue(events[0]['late'])
        finally:
            os.close(r)
            os.close(w)

    def test_drain_bound(self):
        r, w = os.pipe()
        try:
            with subprocess.Popen([sys.executable, '-c', 'pass']) as proc:
                with exit_watch(proc, r, 'poll') as watch, patch('axiom_core.DRAIN_LIMIT', 17):
                    os.waitid(os.P_PID, proc.pid, os.WEXITED | os.WNOWAIT)
                    os.write(w, b'{"phase":"test"}\n'*2)
                    summary = {}
                    task = Lifecycle(Observe(), lambda _: None)
                    wait_events(proc, r, watch, task, self.fail, settlement=summary)
                    self.assertEqual(summary['stream']['drain'], 'limit')
                    self.assertEqual(summary['stream']['received'], 1)
        finally:
            os.close(r)
            os.close(w)

    @unittest.skipUnless(hasattr(os, 'pidfd_open'), 'needs pidfd')
    def test_simultaneous_exit_and_pipe(self):
        r, w = os.pipe()
        try:
            with subprocess.Popen([sys.executable, '-c', 'import os; os.read(0, 1)'],
                                  stdin=subprocess.PIPE) as proc:
                with exit_watch(proc, r, 'auto') as watch:
                    selector, fd = watch
                    if fd is None:
                        self.skipTest('pidfd unavailable')
                    select = selector.select

                    def simultaneous(timeout):
                        os.write(w, b'{"phase":"wait"}\n')
                        proc.stdin.close()
                        os.waitid(os.P_PID, proc.pid, os.WEXITED | os.WNOWAIT)
                        ready = select(1)
                        self.assertEqual({key.fd for key, _ in ready}, {r, fd})
                        return ready

                    rows = []
                    task = Lifecycle(Observe(), rows.append, POLICIES)
                    with patch.object(selector, 'select', side_effect=simultaneous):
                        self.assertEqual(wait_events(proc, r, watch, task, self.fail), 0)
                    self.assertEqual(len(rows), 1)
                    self.assertTrue(rows[0]['late'])
                    self.assertEqual(rows[0]['applied'], {})
        finally:
            os.close(r)
            os.close(w)

    def test_partial_drain_is_not_sender_corruption(self):
        for limit, opened, status in [(8, False, 'limit'), (64, True, 'writer_open'),
                                      (64, False, 'eof')]:
            with self.subTest(status=status):
                r, w = os.pipe()
                try:
                    with subprocess.Popen([sys.executable, '-c', 'pass']) as proc:
                        os.waitid(os.P_PID, proc.pid, os.WEXITED | os.WNOWAIT)
                        os.write(w, b'{"phase":')
                        if not opened:
                            os.close(w)
                            w = None
                        result = {}
                        with exit_watch(proc, r, 'poll') as watch, patch('axiom_core.DRAIN_LIMIT', limit):
                            wait_events(proc, r, watch, Lifecycle(Observe(), self.fail),
                                        lambda _: None, settlement=result)
                    self.assertEqual(result['stream']['drain'], status)
                    self.assertEqual(result['stream']['tail_bytes'], 0 if status == 'eof' else min(limit, 9))
                    self.assertEqual(result['stream']['rejected'], int(status == 'eof'))
                finally:
                    os.close(r)
                    if w is not None:
                        os.close(w)

    def test_log_preserves_streams(self):
        code = 'import sys; print("payload"); print("detail", file=sys.stderr)'
        with tempfile.TemporaryDirectory() as tmp:
            programs = ['runtime.py']
            if os.geteuid() != 0:
                package = Path(tmp)/'events.pyz'
                build(package, ROOT/'deploy/profiles/events.json')
                programs.append(package)
            for n, program in enumerate(programs):
                path = Path(tmp)/f'events-{n}.jsonl'
                result = launch(code, '--event-log', path, program=program)
                self.assertEqual(result.stdout, 'payload\n')
                self.assertEqual(result.stderr, 'detail\n')
                original = path.read_text()
                self.assertEqual(path.stat().st_mode & 0o077, 0)
                last = records(original)[-1]
                self.assertEqual(last['phase'], 'done')
                self.assertEqual('usage' in last, n == 0)
                launch(code, '--event-log', path, program=program, status=2)
                self.assertEqual(path.read_text(), original)

    def test_sink_failure(self):
        with patch('sys.stdout') as out, patch('sys.stderr') as err, event_sink(None) as emit:
            out.write.side_effect = BrokenPipeError()
            emit({'seq': 1})
            emit({'seq': 2})
            self.assertEqual(out.write.call_count, 1)
            self.assertTrue(err.write.called)

    def test_rollback_preserves_first_failure(self):
        backend = object.__new__(Cgroup)
        backend.path = Path('unused')
        failure = OSError(errno.EIO, 'initial')
        with patch.object(backend, 'read', return_value={'cpu.weight':'100','cpu.max':'max 100000'}), \
             patch.object(Path, 'write_text', side_effect=[None, failure, PermissionError(), None]) as write:
            with self.assertRaises(OSError) as caught:
                backend.apply(POLICIES['wait'])
            self.assertIs(caught.exception, failure)
            self.assertEqual(write.call_count, 4)
            self.assertIn('cpu.weight', failure.__notes__[0])
