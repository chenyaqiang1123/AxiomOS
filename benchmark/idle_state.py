"""Observe a single regenerable worker. Signals target only an owned child."""
from contextlib import ExitStack, contextmanager
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import resource
import select
import signal
import sqlite3
import subprocess
import sys
import time

from benchmark.idle_actor import now, until

SEED, BLOCKS = 910, 12
WAITS = (40_000, 220_000)
ARMS = ('keep', 'pause', 'drop', 'timer', 'hint', 'inverse')
CHECK, PREPARE = 50_000, 140_000
ACTOR = Path(__file__).with_name('idle_actor.py')


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


@lru_cache(maxsize=1)
def expected():
    return hashlib.sha256(b''.join(i.to_bytes(4, 'little') * 1024
                                   for i in range(3072))).hexdigest()


def schedule():
    rng = random.Random(SEED)
    for i in range(BLOCKS):
        for wait in rng.sample(WAITS, 2):
            for arm in rng.sample(ARMS, len(ARMS)):
                yield i, wait, arm


def plan(arm, long_hint=None):
    if arm in ('hint', 'inverse'):
        require(type(long_hint) is bool, 'missing bit')
        return 'early' if long_hint else 'keep'
    require(arm in ARMS and long_hint is None, 'bad arm or unsolicited bit')
    return arm


def send(proc, line):
    proc.stdin.write((str(line) + '\n').encode())
    proc.stdin.flush()


def receive(proc):
    require(select.select([proc.stdout], [], [], 4)[0], 'timeout')
    line = proc.stdout.readline()
    require(line, 'child failed')
    return line.decode().strip()


@contextmanager
def spawn(role, core):
    with subprocess.Popen([sys.executable, '-I', '-S', str(ACTOR), role, str(core)],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        try:
            yield proc
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=4)


def retire(proc):
    send(proc, 'exit')
    require(proc.wait(timeout=4) == 0, 'worker exit failed')


def memory(proc):
    if proc is None:
        return 0
    for line in Path(f'/proc/{proc.pid}/smaps_rollup').read_text().splitlines():
        if line.startswith('Anonymous:'):
            return int(line.split()[1])
    raise RuntimeError('no anonymous accounting')


def stop(proc):
    proc.send_signal(signal.SIGSTOP)
    deadline = now() + 1_000_000
    while now() < deadline:
        pid, status = os.waitpid(proc.pid, os.WUNTRACED | os.WNOHANG)
        if pid:
            require(os.WIFSTOPPED(status), 'worker did not stop')
            return
        time.sleep(.0001)
    raise RuntimeError('stop timeout')


def reaped_cpu():
    r = resource.getrusage(resource.RUSAGE_CHILDREN)
    return round(1e6 * (r.ru_utime + r.ru_stime))


def trial(core, block, wait, arm, *, supplied_bit=None):
    expected()
    # Fixture supplies a bit to the hint arms only. No policy sees the duration.
    bit = supplied_bit
    if bit is None and arm in ('hint', 'inverse'):
        require(wait in WAITS, 'only the primary fixture supplies a default bit')
        bit = (wait == WAITS[1]) != (arm == 'inverse')
    with ExitStack() as stack:
        def launch():
            return stack.enter_context(spawn('worker', core))

        initial = reaped_cpu()
        worker = launch()
        base_cpu = int(receive(worker))
        before = memory(worker)
        require(before >= 12288, 'payload not resident')
        peer = stack.enter_context(spawn('peer', core))
        require(receive(peer) == 'ready', 'peer startup')
        start = now() + 15_000
        send(peer, start)
        until(start)
        control = time.process_time_ns()
        chosen = plan(arm, bit)
        origin = now() - start
        gone = began = ready = None
        if chosen == 'pause':
            stop(worker)
        if chosen in ('drop', 'early'):
            retire(worker)
            worker = None
            gone = now() - start

        samples = []
        lag = []
        # Drive expiration and requests on a single monotonic timeline.
        for t in range(5000, wait, 10000):
            if t == CHECK + 5000 and chosen == 'timer':
                until(start + CHECK)
                retire(worker)
                worker = None
                gone = now() - start
            if t == PREPARE + 5000 and chosen in ('early', 'timer'):
                until(start + PREPARE)
                began = now() - start
                worker = launch()
            until(start + t)
            lag.append(now() - start - t)
            # Reaping may overlap a sample. Charge the original footprint
            # up to confirmed exit instead of backdating the saving.
            samples.append(before if gone is not None and t < gone else memory(worker))

        until(start + wait)
        if chosen == 'pause':
            worker.send_signal(signal.SIGCONT)
        if worker is None:
            began = now() - start
            worker = launch()
        if began is not None:
            int(receive(worker))
            ready = now() - start

        send(worker, 'query')
        digest = receive(worker)
        require(digest == expected(), 'incorrect regenerated bytes')
        done = now() - start
        retire(worker)
        used = reaped_cpu() - initial - base_cpu
        overhead = (time.process_time_ns() - control) // 1000
        times = json.loads(receive(peer))
        require(peer.wait(timeout=4) == 0 and len(times) == 350, 'incomplete peer')
        return dict(block=block, wait=wait, arm=arm, origin=origin, before=before,
                    gone=gone, began=began, admitted=ready, done=done,
                    cpu=used, control=overhead, anon=samples, lag=max(lag),
                    peer_tail=sorted(times)[-5:], count=len(times))


DURATIONS = (20, 30, 30, 40, 40, 150, 170, 190, 220, 250)


def jitter_schedule():
    rng = random.Random(911)
    for block in range(12):
        wrong = rng.randrange(5) + 5 * (block % 2)
        for slot in rng.sample(range(10), 10):
            bit = (slot >= 5) != (slot == wrong)
            for arm in rng.sample(['timer', 'hint'], 2):
                yield block, slot, DURATIONS[slot]*1000, arm, bit if arm == 'hint' else None


def run(jitter=False):
    cores = sorted(os.sched_getaffinity(0))
    require(len(cores) >= 2, 'need two CPUs')
    os.sched_setaffinity(0, {cores[1]})
    meta = dict(arch=platform.machine(), kernel=platform.release(), cpus=cores[:2],
                python=platform.python_version(), sqlite=sqlite3.sqlite_version,
                digest=expected(), sha=os.getenv('GITHUB_SHA'), run=os.getenv('GITHUB_RUN_ID'))
    print('IDLE_META ' + json.dumps(meta), flush=True)
    if jitter:
        for block, slot, wait, arm, bit in jitter_schedule():
            row = trial(cores[0], block, wait, arm, supplied_bit=bit)
            row.update(slot=slot, bit=bit)
            print('IDLE_ROW ' + json.dumps(row, separators=(',', ':')), flush=True)
        return
    for args in schedule():
        row = trial(cores[0], *args)
        print('IDLE_ROW ' + json.dumps(row, separators=(',', ':')), flush=True)


if __name__ == '__main__':
    run(jitter='--jitter' in sys.argv)
