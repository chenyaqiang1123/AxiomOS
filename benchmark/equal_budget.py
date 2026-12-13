"""Local, non-root fixed-budget scheduling pilot. Use a trusted zlib 1.3.1 tree."""
import argparse
import collections
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import random
import shutil
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time

from axiom_core import notify, supervise
from benchmark.launch_cost import compile_gate

ARMS = ('default', 'static', 'os', 'hints', 'shuffled')
REV = '51b7f2abdade71cd9bb0e7a373ef2610ec6f9daf'
PERIOD_NS = 3_000_000
PAYLOAD = b'x' * 524288
DIGEST = hashlib.sha256(PAYLOAD).digest()
CLOCK = time.monotonic_ns
STEP = 100_000_000
WRAPPER = """#!/bin/sh
set -eu
read -r mask < placement
printf '%s\\n' "$mask" >> placements
exec taskset -c "$mask" cc "$@"
"""


def worker(folder, first):
    os.chdir(folder)
    for local in (first, not first):
        notify('wait', hints=dict(version=1, local_compute_expected=local,
                                  dependency='local_child' if local else 'remote_service'))
        if local:
            subprocess.run(['make', '-j4', 'CC=./compiler', 'CFLAGS=-O0 -I.', 'static'],
                           check=True, stdout=subprocess.DEVNULL, timeout=30)
        else:
            time.sleep(.25)
    notify('test')
    output = subprocess.check_output(['make', 'teststatic'], timeout=10)
    if b'*** zlib test OK ***' not in output or b'hello world' not in output:
        raise RuntimeError('zlib validation failed')


def serve(fd):
    with socket.socket(fileno=fd) as s:
        while s.recv(1):
            s.sendall(hashlib.sha256(PAYLOAD).digest())


def request(s):
    s.sendall(b'x')
    if s.recv(len(DIGEST), socket.MSG_WAITALL) != DIGEST:
        raise RuntimeError('incorrect service result')


def load(s, stop, ready, latencies, failures):
    try:
        due = CLOCK()
        while not stop.is_set() or due <= stop.at:
            delay = (due - CLOCK()) / 1e9
            if delay > 0:
                time.sleep(delay)
            if stop.is_set() and due > stop.at:
                break
            request(s)
            latencies.append((due, (CLOCK() - due) // 1000))
            ready.set()
            due += PERIOD_NS
    except Exception as exc:
        failures.append(exc)
        ready.set()


def descendants(pid):
    children = collections.defaultdict(list)
    for name in os.listdir('/proc'):
        if name.isdecimal():
            try:
                fields = Path('/proc', name, 'stat').read_bytes().rsplit(b')', 1)[1].split()
                children[int(fields[1])].append(int(name))
            except (OSError, IndexError, ValueError):
                continue
    stack, seen = [pid], {pid}
    while stack:
        for child in children[stack.pop()]:
            if child not in seen:
                seen.add(child)
                stack.append(child)
    return len(seen) - 1


def restrict(arm, count, local, fresh):
    if arm == 'default':
        return False
    if arm == 'static':
        return True
    if arm in ('hints', 'shuffled') and fresh:
        return local
    return count > 0


class Controller:
    def __init__(self, arm, swap, cpus, folder):
        self.arm, self.swap, self.cpus, self.folder = arm, swap, cpus, folder
        self.events, self.trace, self.errors = [], [], []
        self.stop = threading.Event()
        self.lock = threading.Lock()
        self.thread = None

    def attach(self, pid):
        self.pid = pid
        os.sched_setaffinity(pid, self.cpus)
        if os.sched_getaffinity(pid) != set(self.cpus):
            raise RuntimeError('worker affinity mismatch')
        self.start = CLOCK()
        self.tick()
        self.thread = threading.Thread(target=self.loop)
        self.thread.start()

    def tick(self, hint=None):
        with self.lock:
            count = descendants(self.pid)
            flag = hint
            if hint is not None and self.arm == 'shuffled' and self.swap:
                flag = not hint
            single = restrict(self.arm, count, flag, hint is not None)
            mask = self.cpus[1:] if single else self.cpus
            stage = self.folder / 'next'
            stage.write_text(','.join(map(str, mask)) + '\n')
            stage.replace(self.folder / 'placement')
            self.trace.append([(CLOCK()-self.start)//1000, count, hint, int(single)])

    def loop(self):
        try:
            while not self.stop.wait(STEP / 1e9):
                self.tick()
        except Exception as exc:
            self.errors.append(exc)

    def emit(self, row):
        self.events.append(row)
        if row.get('phase') == 'wait' and not row['late']:
            self.tick(row['hints']['local_compute_expected'])

    def close(self):
        self.stop.set()
        if self.thread:
            self.thread.join()


def trial(src, gate, control, data, arm, first, swap, sock):
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        for pattern in ('*.c', '*.h', 'Makefile'):
            for source in src.glob(pattern):
                shutil.copyfile(source, folder / source.name)
        (folder / 'test').mkdir()
        for name in ('example.c', 'minigzip.c'):
            shutil.copyfile(src / 'test' / name, folder / 'test' / name)
        wrapper = folder / 'compiler'
        wrapper.write_text(WRAPPER)
        wrapper.chmod(0o700)
        policy = Controller(arm, swap, data, folder)
        ready, stop = threading.Event(), threading.Event()
        samples, errors = [], []
        client = threading.Thread(target=load, args=(sock, stop, ready, samples, errors))
        client.start()
        try:
            if not ready.wait(5) or errors:
                raise RuntimeError('load generator failed')
            start = CLOCK()
            command = [sys.executable, '-m', 'benchmark.equal_budget', '--worker',
                       str(folder), str(int(first))]
            status = supervise(command, policy, policy.emit, lambda *_: None, native_gate=gate)
            end = CLOCK()
        finally:
            stop.at = CLOCK()
            stop.set()
            client.join()
        if errors or policy.errors or status:
            raise RuntimeError((errors, policy.errors, status))
        if [r.get('phase') for r in policy.events] != ['plan', 'wait', 'wait', 'test', 'done']:
            raise RuntimeError('lost phase')
        if any(r['late'] for r in policy.events if r['phase'] == 'wait'):
            raise RuntimeError('late control')
        durations = [us for due, us in samples if start <= due < end]
        masks = (folder / 'placements').read_text().splitlines()
        if len(durations) < 100 or len(masks) < 15:
            raise RuntimeError('insufficient measured work')
        if not set(masks) <= {str(data[1]), ','.join(map(str, data))}:
            raise RuntimeError('out-of-budget placement')
        return dict(us=(end-start)//1000, rpc_us=durations, trace=policy.trace,
                    pinned=masks.count(str(data[1])), compilers=len(masks))


def p99(row):
    values = row['rpc_us']
    return sorted(values)[math.ceil(.99*len(values))-1]


def summarize(blocks):
    median = statistics.median
    return {a: dict(ms=median([b['runs'][a]['us'] for b in blocks])/1000,
                    p99_ms=median([p99(b['runs'][a]) for b in blocks])/1000,
                    under_5ms=sum(p99(b['runs'][a]) <= 5000 for b in blocks),
                    pinned=median([b['runs'][a]['pinned'] for b in blocks]),
                    faster_than_os=sum(b['runs'][a]['us'] < b['runs']['os']['us'] for b in blocks))
            for a in ARMS}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path)
    parser.add_argument('--blocks', type=int, default=8)
    parser.add_argument('--serve', type=int)
    parser.add_argument('--worker', nargs=2)
    args = parser.parse_args()
    if args.serve is not None:
        return serve(args.serve)
    if args.worker:
        return worker(args.worker[0], bool(int(args.worker[1])))
    cpus = sorted(os.sched_getaffinity(0))
    if len(cpus) < 3 or args.blocks < 1 or not args.source:
        parser.error('three CPUs and a trusted configured zlib source tree required')
    data, control = cpus[:2], cpus[2]
    if 'define ZLIB_VERSION "1.3.1"' not in (args.source / 'zlib.h').read_text():
        raise RuntimeError('unexpected source version')
    rng = random.Random(42)
    plan = [(True, True), (True, False), (False, True), (False, False)] * math.ceil(args.blocks/4)
    rng.shuffle(plan)
    with tempfile.TemporaryDirectory() as tmp:
        gate = Path(tmp) / 'gate'
        compile_gate(gate)
        client, server = socket.socketpair()
        client.settimeout(5)
        with client, server, subprocess.Popen(
                ['taskset', '-c', str(data[0]), sys.executable, '-m', 'benchmark.equal_budget',
                 '--serve', str(server.fileno())], pass_fds=(server.fileno(),)) as service:
            server.close()
            try:
                os.sched_setaffinity(0, {control})
                for _ in range(8):
                    request(client)
                def run(arm, first, swap):
                    return trial(args.source, gate, control, data, arm, first, swap, client)
                run('default', True, False)
                for block, (first, swap) in enumerate(plan[:args.blocks]):
                    runs = {arm: run(arm, first, swap) for arm in rng.sample(ARMS, len(ARMS))}
                    print(json.dumps(dict(block=block, cpus=data, control=control,
                                          kernel=platform.release(), first=first, swap=swap,
                                          runs=runs), separators=(',', ':')), flush=True)
            finally:
                os.sched_setaffinity(0, cpus)
                client.close()
                service.wait(timeout=5)
            if service.returncode:
                raise RuntimeError('service failed')


if __name__ == '__main__':
    main()
