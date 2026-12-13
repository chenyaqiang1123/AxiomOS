"""Measure a single 50 ms CPU-weight intervention in a disposable service."""
from contextlib import contextmanager, ExitStack
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import select
import statistics
import subprocess
import sys
import time

from benchmark.tree_window import delegated_root
from benchmark.weights import place, require, subgroup, us, weight

SEED, BLOCKS = 707, 20
COUNT, PERIOD, STEP = 100, 3000, 50000
LOADS = (20, 80)
POLICIES = {'low': (50, 50), 'equal': (100, 100),
            'late': (100, 200), 'early': (200, 200)}
CHUNK = b'A' * 32768
DIGEST = hashlib.sha256(CHUNK).digest()


def schedule():
    rng = random.Random(SEED)
    for block in range(BLOCKS):
        for load in rng.sample(LOADS, len(LOADS)):
            for policy in rng.sample(list(POLICIES), len(POLICIES)):
                yield block, load, policy


def until(due):
    delay = due - us()
    if delay > 0:
        time.sleep(delay / 1e6)


def work(n):
    for _ in range(n):
        require(hashlib.sha256(CHUNK).digest() == DIGEST, 'digest mismatch')


def sizes(ns):
    return {str(load): max(1, round(PERIOD * 10 * load / ns)) for load in LOADS} | {
        'task': max(1, round(66_000_000 / ns))}


def calibrate():
    work(100)
    samples = []
    for _ in range(7):
        before = time.process_time_ns()
        work(1000)
        samples.append((time.process_time_ns() - before) / 1000)
    return dict(ns=samples, sizes=sizes(statistics.median(samples)))


def actor(role):
    print('ready', flush=True)
    t, n = json.loads(sys.stdin.buffer.readline())
    until(t)
    if role == 'calibrate':
        result = calibrate()
    elif role == 'task':
        begin = us()
        cpu = time.process_time_ns()
        work(n)
        result = [begin - t, us() - t, (time.process_time_ns() - cpu) // 1000]
    else:
        require(role == 'service', 'bad role')
        latency, queue = [], []
        cpu = time.process_time_ns()
        for i in range(COUNT):
            due = t + i * PERIOD
            until(due)
            queue.append(us() - due)
            work(n)
            latency.append(us() - due)
        result = [queue, latency, (time.process_time_ns() - cpu) // 1000]
    print(json.dumps(result), flush=True)


@contextmanager
def spawn(role, group, cpu):
    with subprocess.Popen([sys.executable, '-m', 'benchmark.onset', role],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        try:
            place(group, proc.pid, cpu)
            require(select.select([proc.stdout], [], [], 5)[0] and
                    proc.stdout.readline() == b'ready\n', 'actor startup')
            yield proc
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()


def start(proc, target, n):
    proc.stdin.write((json.dumps([target, n]) + '\n').encode())
    proc.stdin.flush()


def result(proc):
    output, _ = proc.communicate(timeout=5)
    require(proc.returncode == 0, 'actor failed')
    return json.loads(output)


def cpu_us(group):
    return int(dict(line.split() for line in (group / 'cpu.stat').read_text().splitlines())
               ['usage_usec'])


def runnable(path):
    return path.read_bytes().rsplit(b') ', 1)[1].startswith(b'R ')


def observe(task, svc, a, b, target, after):
    # One task per group. R includes both running and ready to run.
    paths = [Path(f'/proc/{p.pid}/stat') for p in (a, b)]
    until(target - 2000)
    before = [cpu_us(task), cpu_us(svc)]
    baseline_at = us() - target
    samples = both = 0
    for i in range(1, 50):
        until(target + 1000 * i)
        if us() >= target + 1000 * (i + 1):
            continue
        r1, r2 = [runnable(p) for p in paths]
        both += int(r1 and r2)
        samples += 1
    until(target + STEP)
    at = us() - target
    delta = [cpu_us(task)-before[0], cpu_us(svc)-before[1]]
    switch = us() - target
    weight(task, after)
    return dict(at=at, switch=switch, written=us()-target,
                baseline_at=baseline_at, cpu=delta, samples=samples, both=both)


def trial(root, core, params, block, load, policy):
    with ExitStack() as stack:
        task = stack.enter_context(subgroup(root, 'task'))
        svc = stack.enter_context(subgroup(root, 'service'))
        for group in (task, svc):
            require((group / 'cpu.max').read_text().split()[0] == 'max' and
                    int((group / 'cpu.weight').read_text()) == 100, 'unexpected group')
        a = stack.enter_context(spawn('task', task, core))
        b = stack.enter_context(spawn('service', svc, core))
        initial, after = POLICIES[policy]
        weight(task, initial)
        target = us() + 20000
        start(a, target, params['task'])
        start(b, target, params[str(load)])
        data = observe(task, svc, a, b, target, after)
        begin, end, task_cpu = result(a)
        queue, latency, svc_cpu = result(b)
        return dict(block=block, load=load, policy=policy, weights=[initial, after],
                    begin=begin, end=end, task_cpu=task_cpu, svc_cpu=svc_cpu,
                    queue=queue, latency=latency, **data)


def run():
    root = delegated_root()
    cores = sorted(os.sched_getaffinity(0))
    require(len(cores) >= 2 and (root / 'cgroup.procs').read_text().split() == [str(os.getpid())]
            and 'cpu' in (root / 'cgroup.controllers').read_text().split(),
            'need private CPU delegation and two logical CPUs')
    control = root / 'controller'
    control.mkdir()
    place(control, os.getpid(), cores[1])
    (root / 'cgroup.subtree_control').write_text('+cpu')
    with subgroup(root, 'calibration') as group, spawn('calibrate', group, cores[0]) as proc:
        start(proc, us() + 10000, 0)
        cal = result(proc)
    meta = dict(arch=platform.machine(), kernel=platform.release(), python=platform.python_version(),
                cores=cores[:2], **cal)
    print('ONSET_META ' + json.dumps(meta), flush=True)
    for args in schedule():
        row = trial(root, cores[0], cal['sizes'], *args)
        print('ONSET_ROW ' + json.dumps(row, separators=(',', ':')), flush=True)


if __name__ == '__main__':
    if len(sys.argv) == 1:
        run()
    else:
        actor(sys.argv[1])
