"""Paired, single-CPU, delegated cgroup v2 pilot. Trusted disposable service only."""
import argparse
from contextlib import contextmanager, ExitStack
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import select
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time

from axiom_core import notify, validate_hints
from benchmark.equal_budget import REV
from benchmark.tree_window import cleanup_group, delegated_root

ARMS = ('default', 'static', 'os', 'hints', 'shuffled')
BURSTS, WIDTH, INTERVAL = 200, 6, 10_000
TICK = 50_000
CHUNK = b'a' * 524288
ANSWER = hashlib.sha256(CHUNK).digest()
MODULE = [sys.executable, '-m', 'benchmark.weights']


def us():
    return time.monotonic_ns() // 1000


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def worker(folder, first):
    os.chdir(folder)
    os.environ['AXIOM_EVENT_FD'] = '1'
    require(sys.stdin.buffer.read(1) == b'x', 'failed admission')
    time.sleep(.125)
    for local in (first, not first):
        notify('wait', hints=dict(version=1, local_compute_expected=local,
                                  dependency='local_child' if local else 'remote_service'))
        require(sys.stdin.buffer.read(1) == b'x', 'missing acknowledgement')
        if local:
            subprocess.run(['make', '-j4', 'CFLAGS=-O1 -I.', 'static'], check=True,
                           timeout=20, stdout=subprocess.DEVNULL)
        else:
            time.sleep(.25)
    out = subprocess.check_output(['make', 'teststatic'], timeout=10)
    require(b'*** zlib test OK ***' in out and b'hello world' in out, 'invalid test output')


def server(fd):
    with socket.socket(fileno=fd) as channel:
        channel.settimeout(20)
        print("ready", flush=True)
        for _ in range(BURSTS * WIDTH):
            require(channel.recv(1) == b'q', 'bad request')
            channel.sendall(hashlib.sha256(CHUNK).digest())


def generator(fd):
    # Schedule by absolute deadlines. Sending never waits for earlier replies.
    with socket.socket(fileno=fd) as channel:
        channel.settimeout(15)
        print("ready", flush=True)
        require(sys.stdin.buffer.read(1) == b'x', 'load gate closed')
        origin = us()
        slips = []

        def send():
            for i in range(BURSTS):
                due = origin + i * INTERVAL
                time.sleep(max(0, due - us()) / 1e6)
                slips.append(us() - due)
                channel.sendall(b'q' * WIDTH)

        thread = threading.Thread(target=send, daemon=True)
        thread.start()
        latencies = []
        for i in range(BURSTS * WIDTH):
            reply = bytearray()
            while len(reply) < len(ANSWER):
                part = channel.recv(len(ANSWER) - len(reply))
                require(part, 'short reply')
                reply.extend(part)
            require(reply == ANSWER, 'wrong digest')
            latencies.append(us() - origin - i // WIDTH * INTERVAL)
        thread.join()
        require(len(slips) == BURSTS, 'missing burst')
        print(json.dumps(dict(origin=origin, worst_slip=max(slips), tail=sorted(latencies)[-16:],
                              requests=len(latencies))))


def place(group, pid, cpu):
    (group / 'cgroup.procs').write_text(str(pid))
    os.sched_setaffinity(pid, {cpu})
    require(os.sched_getaffinity(pid) == {cpu} and
            str(pid) in (group / 'cgroup.procs').read_text().split(), 'placement failed')


def weight(group, value):
    require(value in (50, 100, 200), 'invalid weight')
    path = group / 'cpu.weight'
    path.write_text(str(value))
    require(int(path.read_text()) == value, 'weight readback mismatch')


def pressure(group):
    line = next(x for x in (group / 'cpu.pressure').read_text().splitlines()
                if x.startswith('some '))
    return int(line.split('total=')[1])


def measure(agent, service):
    start = us()
    cpu = int(dict(line.split() for line in (agent / 'cpu.stat').read_text().splitlines())
              ['usage_usec'])
    stalls = pressure(agent), pressure(service)
    return [start, cpu, *stalls, us()-start]


def features(start, end):
    elapsed = max(end[0] - start[0], 1)
    return [(end[i] - start[i]) / elapsed for i in (1, 2, 3)]


def decide(arm, x, hint):
    if arm == 'default':
        return 100
    if arm == 'static' or x[2] >= .20:
        return 50
    demand = x[0] >= .35 or x[1] >= .10
    if arm in ('hints', 'shuffled') and hint is not None:
        demand = hint
    return 200 if demand else 100


def drive(proc, agent, service, arm, swap, start):
    trace = []
    events = []
    latest = None
    expiry = 0
    due = us()
    while True:
        now = us()
        require(now-start < 30_000_000, 'worker timeout')
        ready = select.select([proc.stdout], [], [], max(0, due-now)/1e6)[0]
        flag = None
        if ready:
            raw = proc.stdout.readline()
            if not raw:
                break
            event = json.loads(raw)
            require(event['phase'] == 'wait' and len(events) < 2, 'unexpected phase')
            flag = validate_hints(event['hints'])['local_compute_expected']
            events.append(len(trace))
            latest = not flag if arm == 'shuffled' and swap else flag
            expiry = us() + 100_000
        point = measure(agent, service)
        # Use the closest preceding observation to 100 ms before this decision.
        prev = min(trace, key=lambda x: abs(point[0]-x[0]-100_000)) if trace else point
        w = decide(arm, features(prev, point), latest if point[0] < expiry else None)
        if arm not in ('static', 'default'):
            weight(agent, w)
        trace.append([*point, w, flag])
        if ready:
            proc.stdin.write(b'x')
        due = point[0] + TICK
    require(proc.wait(timeout=2) == 0 and len(events) == 2, 'invalid worker result')
    end = us()
    for point in trace:
        point[0] -= start
    return dict(wall=end-start, trace=trace, events=events)


@contextmanager
def child(args, group, cpu, fds=()):
    with subprocess.Popen([*MODULE, *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          bufsize=0, pass_fds=fds) as proc:
        try:
            place(group, proc.pid, cpu)
            yield proc
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()


@contextmanager
def subgroup(parent, name):
    group = parent / name
    group.mkdir()
    try:
        yield group
    finally:
        cleanup_group(group, sys.exception())


def trial(root, control, cpus, src, arm, first, swap):
    with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
        folder = Path(tmp)
        for pattern in ('*.h', '*.c', 'Makefile'):
            for path in src.glob(pattern):
                shutil.copyfile(path, folder / path.name)
        (folder / 'test').mkdir()
        for name in ('example.c', 'minigzip.c'):
            shutil.copyfile(src / 'test' / name, folder / 'test' / name)
        agent = stack.enter_context(subgroup(root, 'build'))
        service = stack.enter_context(subgroup(root, 'rpc'))
        for group in (agent, service):
            require((group / 'cpu.max').read_text().split()[0] == 'max', 'unexpected quota')
            require(int((group / 'cpu.weight').read_text()) == 100, 'unexpected default')
        if arm == 'static':
            weight(agent, 50)
        a, b = socket.socketpair()
        stack.enter_context(a)
        stack.enter_context(b)
        srv = stack.enter_context(child(['--serve', str(a.fileno())], service, cpus[0], (a.fileno(),)))
        load = stack.enter_context(child(['--load', str(b.fileno())], control, cpus[1], (b.fileno(),)))
        a.close()
        b.close()
        for proc in (load, srv):
            require(select.select([proc.stdout], [], [], 5)[0] and proc.stdout.readline() == b'ready\n',
                    'RPC startup failed')
        start = us()
        job = stack.enter_context(child(['--worker', tmp, str(int(first))], agent, cpus[0]))
        load.stdin.write(b'x')
        job.stdin.write(b'x')
        result = drive(job, agent, service, arm, swap, start)
        require(load.wait(timeout=20) == 0 and srv.wait(timeout=5) == 0, 'RPC failure')
        rpc = json.loads(load.stdout.read())
        origin = rpc.pop('origin')
        require(origin < start + result['trace'][result['events'][0]][0], 'late request start')
        require((agent / 'cgroup.events').read_text().splitlines()[0] == 'populated 0',
                'remaining worker')
        weight(agent, 100)
        return dict(**result, **rpc, offset=origin-start)


def schedule():
    rng = random.Random(706)
    plan = [(a, b) for a in (True, False) for b in (True, False)] * 3
    rng.shuffle(plan)
    for i in range(-4, 0):
        yield i, bool(i % 2), False, ['default']
    for i, (first, swap) in enumerate(plan):
        yield i, first, swap, rng.sample(ARMS, len(ARMS))


def run(source):
    root = delegated_root()
    cpus = sorted(os.sched_getaffinity(0))
    require(len(cpus) >= 3 and (root / 'cgroup.procs').read_text().split() == [str(os.getpid())],
            'need a private delegated service and three logical CPUs')
    require('cpu' in (root / 'cgroup.controllers').read_text().split(), 'no cpu controller')
    require(subprocess.check_output(['git', '-C', source, 'rev-parse', 'HEAD'],
                                    text=True).strip() == REV, 'unexpected zlib revision')
    print('WEIGHT_META ' + json.dumps(dict(arch=platform.machine(), kernel=platform.release(),
          cpus=cpus[:3], python=platform.python_version(), revision=REV,
          compiler=subprocess.check_output(['cc', '-dumpfullversion'], text=True).strip())), flush=True)
    # No internal processes in the domain where cpu is delegated to children.
    # The transient service manager reclaims the controller leaf after this process exits.
    control = root / 'control'
    control.mkdir()
    place(control, os.getpid(), cpus[2])
    (root / 'cgroup.subtree_control').write_text('+cpu')
    for index, first, swap, arms in schedule():
        for arm in arms:
            print(f'Running block {index} {arm}', flush=True)
            row = trial(root, control, cpus, source, arm, first, swap)
            print('WEIGHT_ROW ' + json.dumps(dict(index=index, arm=arm, first=first,
                  swap=swap, **row), separators=(',', ':')), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--worker', nargs=2)
    parser.add_argument('--load', type=int)
    parser.add_argument('--serve', type=int)
    parser.add_argument('--source', type=Path)
    args = parser.parse_args()
    if args.worker:
        worker(args.worker[0], bool(int(args.worker[1])))
    elif args.serve is not None:
        server(args.serve)
    elif args.load is not None:
        generator(args.load)
    elif args.source:
        run(args.source.resolve())
    else:
        parser.error('expected --source PATH')
