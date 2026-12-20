"""Shared memory limits and concurrent Docker recovery on a disposable runner."""
from contextlib import contextmanager, ExitStack
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import random
import re
import select
import subprocess
import sys
import tarfile
import time
import uuid

from benchmark.burst_scope import CAPS, N, MIB, require

BLOCKS, SEED = 12, 1110
POLICIES = {'all': (N, False), 'two': (2, False),
            'hot_all': (N, True), 'hot_two': (2, True)}
PERIOD, COUNT = 2000, 250


def schedule():
    rng = random.Random(SEED)
    for b in range(BLOCKS):
        order = rng.sample(range(N), N)
        for cap in rng.sample(CAPS, len(CAPS)):
            for arm in rng.sample(list(POLICIES), len(POLICIES)):
                yield b, cap, arm, order


def clock():
    return time.monotonic_ns() // 1000


def wait(t):
    if (delta := t - clock()) > 0:
        time.sleep(delta / 1e6)


def peer(cpu):
    os.sched_setaffinity(0, {cpu})
    chunk = b'p'*4096
    digest = hashlib.sha256(chunk).digest()
    print('ready', flush=True)
    for line in sys.stdin:
        start = int(line)
        latency = []
        for i in range(COUNT):
            due = start + i*PERIOD
            wait(due)
            end = time.process_time_ns() + 200000
            while time.process_time_ns() < end:
                require(hashlib.sha256(chunk).digest() == digest, 'peer error')
            latency.append(clock() - due)
        print(json.dumps([len(latency), sorted(latency)[-5:]]), flush=True)


def docker(*args, data=None):
    return subprocess.check_output(['docker', *args], input=data, timeout=50).decode().strip()


def send(p, data):
    p.stdin.write(data)
    p.stdin.flush()


def read(p):
    require(select.select([p.stdout], [], [], 15)[0], 'child timeout')
    line = p.stdout.readline()
    require(line, 'child failed')
    return line.strip()


def call(p, op):
    send(p, (str(op) + '\n').encode())
    return json.loads(read(p))


@contextmanager
def child(*cmd):
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as p:
        try:
            yield p
        finally:
            if p.poll() is None:
                p.stdin.close()
                try:
                    p.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()


@contextmanager
def image(binary):
    tag = 'axiom-wave-' + uuid.uuid4().hex
    payload = io.BytesIO()
    with tarfile.open(fileobj=payload, mode='w') as root:
        root.add(binary, arcname='worker', recursive=False)
        work = tarfile.TarInfo('work')
        work.type, work.uid, work.gid, work.mode = tarfile.DIRTYPE, 65534, 65534, 0o700
        root.addfile(work)
    docker('import', '-', tag, data=payload.getvalue())
    try:
        yield tag
    finally:
        docker('image', 'rm', tag)


@contextmanager
def cohort(tag, cpu):
    name = 'axiomwave' + uuid.uuid4().hex + '.slice'
    require(not (Path('/sys/fs/cgroup') / name).exists(), 'slice already exists')
    with ExitStack() as stack:
        ids, apps = [], []
        for _ in range(N):
            cid = docker('create', '-i', '--pull=never', '--network=none',
                         '--user=65534:65534', '--cap-drop=ALL', '--pids-limit=4',
                         '--security-opt=no-new-privileges', '--workdir=/work',
                         '--memory=96m', '--memory-swap=96m', '--cpuset-cpus='+str(cpu),
                         '--cgroup-parent='+name, tag, '/worker')
            require(re.fullmatch('[a-f0-9]{64}', cid), 'bad container id')
            ids.append(cid)
            stack.callback(docker, 'rm', '-f', cid)
            apps.append(stack.enter_context(child('docker', 'start', '-ai', cid)))
        for p in apps:
            require(len(read(p).split()) == 2, 'bad worker greeting')
        ctl = stack.enter_context(child('sudo', '-n', '/usr/bin/python3', '-I', '-S',
                                        str(Path(__file__).with_name('burst_scope.py')), name, *ids))
        require(read(ctl) == b'ready', 'helper startup')
        yield apps, ctl
        send(ctl, b'end\n')
        require(ctl.wait(timeout=5) == 0, 'helper exit')
        for p in apps:
            send(p, b'q')
        for p in apps:
            require(p.wait(timeout=5) == 0, 'worker exit')


def response(app, kind):
    size, begin, end, minor, major = map(int, read(app).split())
    require(size == (6 if kind == 'h' else 48)*MIB and end >= begin, 'bad scan')
    return begin, end, major


def dispatch(apps, order, arm, due):
    width, barrier = POLICIES[arm]
    records = [[] for _ in apps]

    def phase(kind):
        queue = iter(order)
        active = {}

        def start(i, op):
            sent = clock() - due
            send(apps[i], op.encode())
            active[apps[i].stdout] = (i, op, sent)

        for _ in range(width):
            start(next(queue), kind)
        while active:
            ready = select.select(list(active), [], [], 12)[0]
            require(ready, 'recovery timeout')
            for stream in ready:
                i, op, sent = active.pop(stream)
                begin, end, major = response(apps[i], op)
                records[i].extend([sent, begin-due, end-due, clock()-due, major])
                if op == 'h' and not barrier:
                    start(i, 'f')
                elif (j := next(queue, None)) is not None:
                    start(j, kind)

    phase('h')
    if barrier:
        phase('f')
    return records


def wave(apps, ctl, neighbor, b, cap, arm, order):
    for p in apps:
        send(p, b'f')
    for p in apps:
        response(p, 'f')
    before, partial, cold = call(ctl, cap)
    due = clock()+20000
    send(neighbor, (str(due)+'\n').encode())
    wait(due)
    require(call(ctl, 'go') == 1, 'thaw failed')
    thaw = clock()-due
    scans = dispatch(apps, order, arm, due)
    after = call(ctl, 'finish')
    count, tail = json.loads(read(neighbor))
    require(count == COUNT and not any(x[3] or x[5] or x[6] for x in (before, cold, after)),
            'swap, OOM or truncated peer')
    return dict(b=b, cap=cap, arm=arm, order=order, before=before, cold=cold, after=after,
                partial=partial, thaw=thaw, scans=scans, count=count, tail=tail)


def run(binary):
    cores = sorted(os.sched_getaffinity(0))
    require(len(cores) >= 2, 'need at least two CPUs')
    info = docker('info', '--format', '{{.ServerVersion}} {{.CgroupVersion}} {{.CgroupDriver}}')
    require(info.endswith(' 2 systemd'), 'need unified systemd Docker host')
    meta = dict(arch=platform.machine(), kernel=platform.release(), docker=info,
                cpu=cores[0], host_cpus=len(cores), sha=os.getenv('GITHUB_SHA'),
                run=os.getenv('GITHUB_RUN_ID'))
    print('WAVE_META ' + json.dumps(meta), flush=True)
    with image(binary) as tag, child(sys.executable, '-m', 'benchmark.restore_burst',
                                    '--peer', str(cores[0])) as neighbor:
        require(read(neighbor) == b'ready', 'no peer')
        os.sched_setaffinity(0, {cores[1]})
        import itertools
        for _, trials in itertools.groupby(schedule(), key=lambda entry: entry[0]):
            with cohort(tag, cores[0]) as (apps, ctl):
                for args in trials:
                    r = wave(apps, ctl, neighbor, *args)
                    print('WAVE_ROW ' + json.dumps(r, separators=(',', ':')), flush=True)


if __name__ == '__main__':
    if sys.argv[1] == '--peer':
        peer(int(sys.argv[2]))
    else:
        run(sys.argv[1])
