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

    def event(self, phase, *, late=False, hints=None):
        if self.phase in TERMINAL:
            raise ValueError('terminal task')
        if phase not in PHASES and phase not in TERMINAL:
            raise ValueError('invalid phase')
        if self.phase == 'created' and phase in TERMINAL:
            raise ValueError('task not started')
        applied = {}
        if not late and phase in PHASES and self.policies is not None:
            applied = self.backend.apply(self.policies[phase])
        self.phase = phase
        self.seq += 1
        record = dict(seq=self.seq, phase=phase, monotonic_ns=time.monotonic_ns(),
                      backend=type(self.backend).__name__, applied=applied, late=late)
        if hints is not None:
            record['hints'] = hints
        self.emit(record)


class Observe:
    def attach(self, pid):
        pass

    def apply(self, policy):
        return {}

    def close(self):
        pass


def validate_hints(hints):
    """Versioned observations only. A hint must never be passed to backend.apply."""
    fields = {'version', 'dependency', 'local_compute_expected',
              'latency_sensitive', 'concurrency_hint'}
    if not isinstance(hints, dict) or set(hints) - fields or len(hints) < 2:
        raise ValueError('invalid hint fields')
    if type(hints.get('version')) is not int or hints['version'] != 1:
        raise ValueError('invalid hint version')
    if 'dependency' in hints and hints['dependency'] not in (
            'local_child', 'remote_service', 'local_io', 'none', 'unknown'):
        raise ValueError('invalid dependency')
    for flag in ('local_compute_expected', 'latency_sensitive'):
        if flag in hints and type(hints[flag]) is not bool:
            raise ValueError('expected boolean')
    if 'concurrency_hint' in hints:
        n = hints['concurrency_hint']
        if type(n) is not int or not 0 <= n <= 65535:
            raise ValueError('invalid concurrency hint')
    return hints


def notify(phase, *, hints=None):
    if phase not in PHASES:
        raise ValueError('unknown phase')
    record = {'phase': phase}
    if hints is not None:
        record['hints'] = validate_hints(hints)
    os.write(int(os.environ['AXIOM_EVENT_FD']), (json.dumps(record) + '\n').encode())


MAX_LINE = 1024
DRAIN_LIMIT = 256 * 1024


def cli_status(rc):
    return rc if rc >= 0 else 128 - rc


@contextmanager
def event_sink(path):
    """Opening the sink is admission. A later write failure must not kill a job."""
    stream = sys.stdout
    if path is not None:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        stream = os.fdopen(fd, 'w', encoding='utf-8')

    failed = False

    def emit(record):
        nonlocal failed
        if failed:
            return
        try:
            print(json.dumps(record), file=stream, flush=True)
        except OSError as error:
            failed = True
            try:
                print(f'event output disabled: {error}', file=sys.stderr)
            except OSError:
                pass

    try:
        yield emit
    finally:
        if path is not None:
            try:
                stream.close()
            except OSError as error:
                if not failed:
                    raise


class Frames:
    """Limit retained bytes even if a writer never sends a delimiter."""
    def __init__(self, emit):
        self.emit = emit
        self.pending = b''
        self.discard = False
        self.rejected = 0

    def reject(self):
        self.rejected += 1
        self.emit({'rejected': True})

    def feed(self, chunk):
        parts = chunk.split(b'\n')
        for i, part in enumerate(parts):
            complete = i < len(parts) - 1
            if self.discard:
                self.discard = not complete
                continue
            if len(self.pending) + len(part) > MAX_LINE:
                self.reject()
                self.pending = b''
                self.discard = not complete
                continue
            self.pending += part
            if not complete:
                continue
            line, self.pending = self.pending, b''
            try:
                message = json.loads(line.decode('utf-8'))
                phase = message['phase']
                hints = validate_hints(message['hints']) if 'hints' in message else None
                if not isinstance(phase, str) or phase not in PHASES:
                    raise ValueError('invalid phase')
            except (ValueError, KeyError, TypeError, RecursionError):
                self.reject()
                continue
            yield phase, hints

    def finish(self):
        if self.pending:
            self.reject()
            self.pending = b''


class ChildExit:
    """Single wait4 owner on the normal path. Keep Popen's returncode in sync."""
    def __init__(self, proc):
        self.proc = proc
        self.usage = None

    def collect(self, block=False):
        if self.proc.returncode is None:
            pid, status, usage = os.wait4(self.proc.pid, 0 if block else os.WNOHANG)
            if pid:
                self.proc.returncode = os.waitstatus_to_exitcode(status)
                self.usage = dict(user_seconds=usage.ru_utime, system_seconds=usage.ru_stime,
                                  max_rss_kib=usage.ru_maxrss)
        return self.proc.returncode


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


def wait_events(proc, pipe, watch, task, emit, *, settlement=None):
    """Consume live records, then drain queued data without waiting for other writers."""
    selector, fd = watch
    child = ChildExit(proc)
    frames = Frames(emit)
    late = 0
    received = 0

    def process(chunk):
        nonlocal received, late
        for phase, hints in frames.feed(chunk):
            received += 1
            if child.collect() is None:
                try:
                    task.event(phase, hints=hints)
                    continue
                except ProcessLookupError:
                    # Only suppress a backend lookup race when the exit is confirmed.
                    if child.collect() is None:
                        raise
            task.event(phase, late=True, hints=hints)
            late += 1

    while child.collect() is None:
        ready = selector.select(.05 if fd is None else None)
        if fd is not None and any(key.fd == fd for key, _ in ready):
            break
        if ready:
            chunk = os.read(pipe, 4096)
            if not chunk:
                break
            process(chunk)
    rc = child.collect(block=True)
    os.set_blocking(pipe, False)
    remaining = DRAIN_LIMIT
    state = 'limit'
    while remaining:
        try:
            chunk = os.read(pipe, min(4096, remaining))
        except BlockingIOError:
            state = 'writer_open'
            break
        if not chunk:
            state = 'eof'
            break
        remaining -= len(chunk)
        process(chunk)
    # A bounded or still-open stream does not prove a protocol violation.
    tail_bytes = len(frames.pending) if state != 'eof' else 0
    if state == 'eof':
        frames.finish()
    if settlement is not None:
        settlement.update(returncode=rc, usage=child.usage,
                          stream=dict(received=received, late=late,
                                      rejected=frames.rejected, drain=state, tail_bytes=tail_bytes))
    return rc


def supervise(cmd, backend, emit, sampler, policies=None, *, exit_mode="auto",
              passthrough=False, include_usage=True, native_gate=None):
    """The first sample precedes command exec. Later samples are best effort."""
    if not cmd:
        raise ValueError('missing command')
    launcher = [sys.executable, '-I', '-S', '-c', BOOTSTRAP]
    if native_gate is not None:
        if not os.path.isabs(native_gate) or not os.path.isabs(cmd[0]):
            raise ValueError('native gate and command require absolute paths')
        launcher = [native_gate]
    r = w = gate = release = proc = None
    try:
        r, w = os.pipe()
        gate, release = os.pipe()
        env = dict(os.environ, AXIOM_EVENT_FD=str(w))
        proc = subprocess.Popen([*launcher, str(gate), *cmd],
                                env=env, pass_fds=(w, gate), stdout=None if passthrough else sys.stderr)
        os.close(w)
        w = None
        os.close(gate)
        gate = None
        backend.attach(proc.pid)

        settlement = {}

        def log(event):
            data = None
            if event['phase'] in TERMINAL:
                event.update(settlement)
            elif not event['late']:
                initial = event['seq'] == 1
                event['sample_scope'] = 'pre_exec' if initial else 'live_process'
                data = sampler(proc.pid, initial)
            emit(dict(event, telemetry=data))

        task = Lifecycle(backend, log, policies)
        with exit_watch(proc, r, exit_mode) as watch:
            task.event('plan')
            os.write(release, b'x')
            os.close(release)
            release = None
            rc = wait_events(proc, r, watch, task, emit, settlement=settlement)
            if not include_usage:
                del settlement['usage']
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
