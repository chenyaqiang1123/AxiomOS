"""Cooperative lifecycle and supervision. No Linux resource-control backend."""
from contextlib import contextmanager
import errno
import json
import os
import selectors
import subprocess
import sys
import time


PHASES = frozenset(('plan', 'compile', 'test', 'wait'))
TERMINAL = ('done', 'failed')


class Lifecycle:
    def __init__(self, backend, emit, policies=None):
        self.backend = backend
        self.emit = emit
        self.phase = 'created'
        self.seq = 0
        self.policies = policies

    def event(self, phase):
        if self.phase in TERMINAL:
            raise ValueError('terminal task')
        if phase not in PHASES and phase not in TERMINAL:
            raise ValueError('invalid phase')
        if self.phase == 'created' and phase in TERMINAL:
            raise ValueError('task not started')
        applied = {}
        if phase in PHASES and self.policies is not None:
            applied = self.backend.apply(self.policies[phase])
        self.phase = phase
        self.seq += 1
        self.emit(dict(seq=self.seq, phase=phase, monotonic_ns=time.monotonic_ns(),
                       backend=type(self.backend).__name__, applied=applied))


class Observe:
    def attach(self, pid):
        pass

    def apply(self, policy):
        return {}

    def close(self):
        pass


def notify(phase):
    if phase not in PHASES:
        raise ValueError('unknown phase')
    os.write(int(os.environ['AXIOM_EVENT_FD']), (json.dumps({'phase': phase}) + '\n').encode())


def consume(buf, proc, task, emit):
    while b'\n' in buf:
        line, buf = buf.split(b'\n', 1)
        try:
            if len(line) > 1024:
                raise ValueError('oversize')
            phase = json.loads(line)['phase']
            if not isinstance(phase, str) or phase not in PHASES:
                raise ValueError('invalid phase')
        except (ValueError, KeyError, TypeError):
            emit({'rejected': True})
            continue
        if proc.poll() is None:
            task.event(phase)
    if len(buf) > 1024:
        raise ValueError('oversize incomplete event')
    return buf


BOOTSTRAP = """
import os, sys
gate = int(sys.argv[1])
ready = os.read(gate, 1)
os.close(gate)
if ready != b'x':
    sys.exit(125)
os.execvp(sys.argv[2], sys.argv[2:])
"""


@contextmanager
def exit_watch(proc, pipe, mode='auto'):
    """Register before release. Unknown errors, including fd exhaustion, propagate."""
    if mode not in ('auto', 'poll', 'pidfd'):
        raise ValueError('invalid exit mode')
    fd = None
    with selectors.DefaultSelector() as selector:
        selector.register(pipe, selectors.EVENT_READ)
        try:
            if mode != 'poll':
                try:
                    acquire = getattr(os, 'pidfd_open', None)
                    if acquire is None:
                        raise OSError(errno.ENOSYS, 'pidfd_open unavailable')
                    fd = acquire(proc.pid)
                    selector.register(fd, selectors.EVENT_READ)
                except OSError as exc:
                    if mode != 'auto' or exc.errno not in (
                            errno.ENOSYS, errno.EPERM, errno.EACCES, errno.ENODEV,
                            errno.EOPNOTSUPP):
                        raise
                    if fd is not None:
                        os.close(fd)
                        fd = None
            yield selector, fd
        finally:
            if fd is not None:
                os.close(fd)


def wait_events(proc, pipe, watch, task, emit):
    """Observe the direct child only. Event delivery remains best effort."""
    selector, fd = watch
    buf = b''
    while proc.poll() is None:
        ready = selector.select(.05 if fd is None else None)
        if fd is not None and any(key.fd == fd for key, _ in ready):
            break
        if ready:
            chunk = os.read(pipe, 4096)
            if not chunk:
                break
            buf = consume(buf + chunk, proc, task, emit)
    return proc.wait()


def supervise(cmd, backend, emit, sampler, policies=None, *, exit_mode="auto"):
    """The first sample precedes command exec. Later samples are best effort."""
    if not cmd:
        raise ValueError('missing command')
    r = w = gate = release = proc = None
    try:
        r, w = os.pipe()
        gate, release = os.pipe()
        env = dict(os.environ, AXIOM_EVENT_FD=str(w))
        proc = subprocess.Popen([sys.executable, '-I', '-S', '-c', BOOTSTRAP, str(gate), *cmd],
                                env=env, pass_fds=(w, gate), stdout=sys.stderr)
        os.close(w)
        w = None
        os.close(gate)
        gate = None
        backend.attach(proc.pid)

        def log(event):
            data = None
            if event['phase'] not in TERMINAL:
                data = sampler(proc.pid, event['seq'] == 1)
            emit(dict(event, telemetry=data))

        task = Lifecycle(backend, log, policies)
        with exit_watch(proc, r, exit_mode) as watch:
            task.event('plan')
            os.write(release, b'x')
            os.close(release)
            release = None
            rc = wait_events(proc, r, watch, task, emit)
        task.event('done' if rc == 0 else 'failed')
        return rc
    finally:
        for fd in (r, w, gate, release):
            if fd is not None:
                os.close(fd)
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait()
        backend.close()
