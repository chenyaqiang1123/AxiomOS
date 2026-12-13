"""Compare live cgroup CPU to the parent's waited-child counters on Linux."""
import json
import os
from pathlib import Path
import platform
import select
import subprocess
import sys
import tempfile
import time
import uuid

from axiom_proc import open_stat

ROOT = Path(__file__).resolve().parents[1]
BUILDS = 6
EXPECTED = b'5 policy assertions passed (native C, not BPF)\n'


def delegated_root():
    if os.geteuid() == 0:
        raise RuntimeError('use a non-root delegated service')
    mount = Path('/sys/fs/cgroup')
    path, = [s[3:] for s in Path('/proc/self/cgroup').read_text().splitlines()
             if s.startswith('0::')]
    if not path.startswith('/') or path == '/' or '..' in Path(path).parts:
        raise RuntimeError('a dedicated cgroup v2 service is required')
    parent = mount / path.lstrip('/')
    if not (parent / 'cgroup.controllers').is_file() or parent.stat().st_uid != os.getuid():
        raise RuntimeError('expected an owned, delegated cgroup')
    return parent


def gate():
    if sys.stdin.buffer.read(1) != b'x':
        raise RuntimeError('controller disconnected')


def driver():
    print('ready', flush=True)
    gate()
    worker = os.fork()
    if not worker:
        try:
            with tempfile.TemporaryDirectory() as directory:
                binary = Path(directory) / 'test'
                for _ in range(BUILDS):
                    subprocess.run(['cc', '-std=c11', ROOT / 'kernel/test_policy.c',
                                    '-o', binary], check=True, timeout=10)
                    if subprocess.check_output([binary], timeout=5) != EXPECTED:
                        raise RuntimeError('policy test failed')
        except Exception:
            import traceback
            traceback.print_exc()
            os._exit(1)
        os._exit(0)
    result = os.waitid(os.P_PID, worker, os.WEXITED | os.WNOWAIT)
    if result.si_code != os.CLD_EXITED or result.si_status:
        os.waitpid(worker, 0)
        raise RuntimeError('worker failed')
    print('unreaped', flush=True)
    gate()
    os.waitpid(worker, 0)
    print('reaped', flush=True)
    gate()


def read_point(group, pid, epoch):
    start = time.monotonic_ns()
    usage = int(dict(line.split() for line in (group / 'cpu.stat').read_text().splitlines())
                ['usage_usec'])
    stat = open_stat(pid)
    stop = time.monotonic_ns()
    return [(start-epoch)//1000, usage, int(stat[11])+int(stat[12]),
            int(stat[13])+int(stat[14]), (stop-start)//1000]


def handshake(proc, expected):
    if not select.select([proc.stdout], [], [], 10)[0] or proc.stdout.readline().strip() != expected:
        raise RuntimeError(f'missing {expected!r}')


def advance(proc):
    proc.stdin.write(b'x')
    proc.stdin.flush()


def measure(proc, group):
    handshake(proc, b'ready')
    (group / 'cgroup.procs').write_text(str(proc.pid))
    if (group / 'cgroup.procs').read_text().split() != [str(proc.pid)]:
        raise RuntimeError('driver placement mismatch')
    epoch = time.monotonic_ns()
    first = read_point(group, proc.pid, epoch)
    advance(proc)
    points = []
    while not select.select([proc.stdout], [], [], .010)[0]:
        if time.monotonic_ns()-epoch > 60_000_000_000:
            raise TimeoutError('build timeout')
        points.append(read_point(group, proc.pid, epoch))
    handshake(proc, b'unreaped')
    held = read_point(group, proc.pid, epoch)
    advance(proc)
    handshake(proc, b'reaped')
    last = read_point(group, proc.pid, epoch)
    advance(proc)
    if proc.wait(timeout=5):
        raise RuntimeError('driver failed')
    if (group / 'cgroup.procs').read_text().strip():
        raise RuntimeError('unexpected processes remain')
    return dict(start=first, samples=points, unreaped=held, reaped=last)


def cleanup_group(group, primary):
    """Only terminate members of the disposable group created by this trial."""
    try:
        def populated():
            return dict(line.split() for line in (group / 'cgroup.events').read_text().splitlines())['populated'] == '1'
        if primary is not None and populated():
            (group / 'cgroup.kill').write_text('1')
        deadline = time.monotonic() + 2
        while populated() and time.monotonic() < deadline:
            time.sleep(.01)
        group.rmdir()
    except Exception as cleanup:
        if primary is None:
            raise
        primary.add_note(f'group cleanup failed: {cleanup}')


def trial(parent):
    group = parent / ('axiom-' + uuid.uuid4().hex)
    group.mkdir()
    try:
        with subprocess.Popen([sys.executable, '-m', 'benchmark.tree_window', '--driver'],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, cwd=ROOT) as proc:
            try:
                return measure(proc, group)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
    finally:
        cleanup_group(group, sys.exception())


def check(row):
    start, held, last = row['start'], row['unreaped'], row['reaped']
    if not any(start[1] < p[1] and p[3] == start[3] for p in row['samples']):
        raise RuntimeError('no observed group CPU increase before reap')
    if not (held[1] > start[1] and start[3] == held[3] < last[3]):
        raise RuntimeError('unexpected accounting transition')


def main():
    if sys.argv[1:] == ['--driver']:
        return driver()
    parent = delegated_root()
    for i in range(3):
        row = dict(protocol='tree-window-1', arch=platform.machine(), kernel=platform.release(),
                   python=platform.python_version(), hz=os.sysconf('SC_CLK_TCK'),
                   compiler=subprocess.check_output(['cc', '-dumpfullversion'], text=True).strip(),
                   builds=BUILDS, trial=i, **trial(parent))
        print('AXIOM_WINDOW ' + json.dumps(row, separators=(',', ':')), flush=True)
        check(row)


if __name__ == '__main__':
    main()
