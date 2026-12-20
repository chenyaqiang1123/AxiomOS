"""Compare the value of pending range sizes during concurrent SQLite recovery."""
import hashlib
import itertools
import json
import os
from pathlib import Path
import platform
import random
import select
import sys
import time

from benchmark.restore_burst import (CAPS, MIB, N, call, child, clock, cohort,
                                     docker, image, read, require, send, set_cpus, wait)

ROWS = 6144
RANGES = (256, 512, 1024, 1536, 2048, 3072)
ARMS = ('eager', 'barrier', 'free', 'reserve')
SEED, BLOCKS = 1212, 12


def series():
    logs = []
    for arch in ('x86_64', 'aarch64'):
        path = Path(__file__).with_name(f'onset-1-{arch}.json')
        logs.append([us for row in json.loads(path.read_text())['rows'] for us in row['latency']])
    require(all(len(v) == 16000 for v in logs), 'unexpected source')
    # Sample across both complete runs. Enlarge records, never multiply observations.
    return [logs[i % 2][(i//2)*16000//(ROWS//2)] for i in range(ROWS)]


def expected(values):
    return {n: (n, sum(values[:n]), max(values[:n])) for n in (*RANGES, ROWS)}


def schedule():
    rng = random.Random(SEED)
    for block in range(BLOCKS):
        order = rng.sample(range(N), N)
        sizes = rng.sample(RANGES, N)
        for cap in rng.sample(CAPS, 2):
            for arm in rng.sample(ARMS, len(ARMS)):
                yield block, cap, arm, order, sizes


REPEAT_SEED, GROUPS = 1213, 16


def balanced():
    """One recorded common first wave, then a balanced four-treatment sequence."""
    rng = random.Random(REPEAT_SEED)
    rows = [0, 1, 2, 3]
    for group in range(GROUPS//4):
        rng.shuffle(rows)
        for k, offset in enumerate(rows):
            b = group*4 + k
            order = rng.sample(range(N), N)
            sizes = rng.sample(RANGES, N)
            yield b, 208, 'eager', order, sizes
            for step in (0, 1, 3, 2):
                yield b, 208, ARMS[(offset+step) % 4], order, sizes


def admit(arm, cap, current, pending, active):
    """Conservative estimates charge full ranges even when partly resident."""
    require(arm in ARMS and cap in CAPS, 'bad policy')
    if not pending or arm == 'eager':
        return True
    if arm == 'barrier':
        return False
    reserve = sum(pending) if arm == 'reserve' else 0
    return current + (reserve + (active+1)*ROWS)*4096 <= cap*MIB


def query(p, want):
    begin, end, *result = map(int, read(p).split())
    require(tuple(result) == want and begin <= end, 'wrong SQL answer')
    return begin, end


def monitor(cpu):
    os.sched_setaffinity(0, {cpu})
    data = b'p'*4096
    answer = hashlib.sha256(data).digest()
    print('ready', flush=True)
    for line in sys.stdin:
        start = int(line)
        values = []
        until = None
        while until is None or start + len(values)*2000 < until:
            due = start + len(values)*2000
            wait(due)
            if until is None and select.select([sys.stdin], [], [], 0)[0]:
                until = max(start + 500000, int(sys.stdin.readline()))
                if due >= until:
                    break
            stop = time.process_time_ns() + 200000
            while time.process_time_ns() < stop:
                require(hashlib.sha256(data).digest() == answer, 'peer error')
            values.append(clock()-due)
        count = (until-start+1999)//2000
        require(len(values) >= count >= 250, 'short service window')
        print(json.dumps([count, sorted(values[:count])[-1-count//100:]]), flush=True)


def snapshot(root):
    current = int((root/'memory.current').read_text())
    events = dict(x.split() for x in (root/'memory.events').read_text().splitlines())
    return current, int(events['max'])


def execute(apps, order, sizes, arm, cap, answers, due, observe):
    records = [[] for _ in apps]
    waiting, active, backlog = {}, set(), []
    samples = []

    def launch(i, n):
        records[i].append(clock()-due)
        send(apps[i], f'{n}\n'.encode())
        waiting[apps[i].stdout] = (i, n)

    for i in order:
        launch(i, sizes[i])
    while waiting:
        ready = select.select(list(waiting), [], [], 15)[0]
        require(ready, 'query timeout')
        for stream in ready:
            i, n = waiting.pop(stream)
            begin, end = query(apps[i], answers[n])
            records[i].extend([begin-due, end-due, clock()-due])
            if n == ROWS:
                active.remove(i)
            else:
                backlog.append(i)
            if backlog:
                current, events = observe()
                pending = [size for _, size in waiting.values() if size != ROWS]
                before = len(backlog)
                while backlog and admit(arm, cap, current, pending, len(active)):
                    j = backlog.pop(0)
                    launch(j, ROWS)
                    active.add(j)
                samples.append([i, current, events, before-len(backlog)])
    require(not backlog and not active, 'unfinished work')
    return records, samples


def run(binary, repeat=False):
    cpus = sorted(os.sched_getaffinity(0))
    info = docker('info', '--format', '{{.ServerVersion}} {{.CgroupVersion}} {{.CgroupDriver}}')
    require(len(cpus) >= 3 and info.endswith(' 2 systemd'), 'need 3 CPUs and cgroup v2')
    answers = expected(series())
    print('SQL_META ' + json.dumps(dict(arch=platform.machine(), kernel=platform.release(),
          cpus=cpus, docker=info, sha=os.getenv('GITHUB_SHA'), run=os.getenv('GITHUB_RUN_ID'),
          answers=answers)), flush=True)
    with image(binary) as tag, child(sys.executable, '-m', 'benchmark.query_admission',
                                    '--peer', str(cpus[0])) as peer:
        require(read(peer) == b'ready', 'peer')
        os.sched_setaffinity(0, {cpus[1]})
        sequence = balanced() if repeat else schedule()
        for _, trials in itertools.groupby(sequence, key=lambda x: x[0]):
            with cohort(tag, cpus[0]) as (apps, ctl, ids):
                set_cpus(ids, [cpus[0], cpus[2]])
                name = docker('inspect', '--format', '{{.HostConfig.CgroupParent}}', ids[0])
                from benchmark.burst_scope import paths
                root, _ = paths(name, ids)
                for b, cap, arm, order, sizes in trials:
                    for p in apps:
                        send(p, f'{ROWS}\n'.encode())
                    for p in apps:
                        query(p, answers[ROWS])
                    warm, partial, cold = call(ctl, cap)
                    due = clock()+20000
                    send(peer, f'{due}\n'.encode())
                    wait(due)
                    require(call(ctl, 'go') == 1, 'thaw')
                    thaw = clock()-due
                    scans, decisions = execute(apps, order, sizes, arm, cap, answers,
                                               due, lambda: snapshot(root))
                    last = max(s[7] for s in scans)
                    send(peer, f'{due+last}\n'.encode())
                    end = call(ctl, 'finish')
                    count, tail = json.loads(read(peer))
                    require(not any(x[3] or x[5] or x[6] for x in (warm, cold, end)), 'swap/OOM')
                    row = dict(b=b, cap=cap, arm=arm, order=order, sizes=sizes, warm=warm,
                               partial=partial, cold=cold, end=end, thaw=thaw, scans=scans,
                               decisions=decisions, count=count, tail=tail)
                    print('SQL_ROW '+json.dumps(row, separators=(',', ':')), flush=True)


if __name__ == '__main__':
    if sys.argv[1] == '--header':
        print('static const int samples[] = {' + ','.join(map(str, series())) + '};')
    elif sys.argv[1] == '--peer':
        monitor(int(sys.argv[2]))
    else:
        run(sys.argv[1], '--balanced' in sys.argv)
