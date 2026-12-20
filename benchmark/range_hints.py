"""Hold SQL and range totals constant while changing hint attribution."""
import itertools
import json
import os
import platform
import random
import select
import sys

from benchmark import query_admission as q
from benchmark.burst_scope import paths, require

ARMS = ('exact', 'shuffled', 'free', 'one', 'zero')
BLOCKS, SEED, CAP = 20, 1313, 208
FIELDS = ('b', 'arm', 'order', 'sizes', 'hints', 'warm', 'partial', 'cold',
          'thaw', 'scans', 'decisions', 'end', 'count', 'tail')


def rotate(sizes, offset):
    require(sorted(sizes) == list(q.RANGES) and 1 <= offset < q.N, 'wrong rotation')
    return [q.RANGES[(q.RANGES.index(v)+offset) % q.N] for v in sizes]


def schedule():
    # Each of the ten sequences occurs twice. Each nonzero rank shift occurs four times.
    rng = random.Random(SEED)
    layout = []
    for repeat in range(2):
        for reverse in [False, True]:
            for start in range(5):
                steps = (0, 1, 4, 2, 3)
                if reverse:
                    steps = steps[::-1]
                arms = [ARMS[(start+s) % 5] for s in steps]
                layout.append((arms, 1+(start + 2*repeat + int(reverse)) % 5))
    rng.shuffle(layout)
    for b, (arms, shift) in enumerate(layout):
        order = rng.sample(range(q.N), q.N)
        sizes = rng.sample(q.RANGES, q.N)
        for arm in ['initial', *arms]:
            hints = (rotate(sizes, shift) if arm == 'shuffled'
                     else sizes.copy() if arm == 'exact' else [])
            yield b, arm, order, sizes, hints


TIERS = ('exact', 'binary', 'ternary', 'one', 'zero')
TIER_SEED = 1314
SCALES = (4, 6, 7, 8, 10)


def quantize(n, arm):
    if arm == 'binary':
        return 512 if n <= 1024 else 2048
    if arm == 'ternary':
        return 384 if n <= 512 else 1280 if n <= 1536 else 2560
    require(arm == 'exact', 'unknown hint kind')
    return n


def tier_schedule():
    rng = random.Random(TIER_SEED)
    layout = []
    for rep in range(4):
        for start in range(5):
            steps = (0, 1, 4, 2, 3) if rep%2 == 0 else (3, 2, 4, 1, 0)
            arms = [TIERS[(start+s) % 5] for s in steps]
            layout.append((arms, SCALES[(start + rep) % 5]))
    rng.shuffle(layout)
    for b, (arms, scale) in enumerate(layout):
        order = rng.sample(range(q.N), q.N)
        sizes = rng.sample([v*scale//8 for v in q.RANGES], q.N)
        for arm in ['initial', *arms]:
            hints = [quantize(v, arm) for v in sizes] if arm in TIERS[:3] else []
            yield b, arm, order, sizes, hints


def answers_for(tiers):
    data = q.series()
    answers = q.expected(data)
    if tiers:
        for scale in SCALES:
            for v in q.RANGES:
                n = v*scale//8
                answers[n] = (n, sum(data[:n]), max(data[:n]))
    return answers


def release(arm, current, pending, active, issued, queued):
    """Return the number of full scans to start now. No true ranges passed separately."""
    require(arm in (*ARMS, 'initial', 'binary', 'ternary'), 'unknown arm')
    if not pending or arm == 'initial':
        return queued
    if arm == 'zero':
        return 0
    if arm == 'one':
        return min(queued, max(0, 1-issued))
    mode = 'free' if arm == 'free' else 'reserve'
    n = 0
    while n < queued and q.admit(mode, CAP, current, pending, active+n):
        n += 1
    return n


def execute(apps, order, sizes, arm, hints, answers, due, observe):
    scans, decisions = [[] for _ in apps], []
    waiting, active, backlog = {}, set(), []
    pending, issued = set(order), 0

    def launch(i, n):
        scans[i].append(q.clock()-due)
        q.send(apps[i], f'{n}\n'.encode())
        waiting[apps[i].stdout] = (i, n)

    for i in order:
        launch(i, sizes[i])
    while waiting:
        ready = select.select(list(waiting), [], [], 15)[0]
        require(ready, 'query timeout')
        for stream in ready:
            i, n = waiting.pop(stream)
            begin, end = q.query(apps[i], answers[n])
            scans[i].extend([begin-due, end-due, q.clock()-due])
            if n == q.ROWS:
                active.remove(i)
            else:
                pending.remove(i)
                backlog.append(i)
            if backlog:
                current, events = observe()
                remaining = [hints[j] if hints else 0 for j in pending]
                count = release(arm, current, remaining, len(active), issued, len(backlog))
                for _ in range(count):
                    j = backlog.pop(0)
                    launch(j, q.ROWS)
                    active.add(j)
                    issued += 1
                decisions.append([i, current, events, count])
    require(issued == q.N and not (pending or backlog or active), 'unfinished work')
    return scans, decisions


def run(binary, tiers=False):
    cpus = sorted(os.sched_getaffinity(0))
    info = q.docker('info', '--format', '{{.ServerVersion}} {{.CgroupVersion}} {{.CgroupDriver}}')
    require(len(cpus) >= 3 and info.endswith(' 2 systemd'), 'need 3 CPUs and cgroup v2')
    answers = answers_for(tiers)
    meta = dict(arch=platform.machine(), kernel=platform.release(), cpus=cpus, docker=info,
                sha=os.getenv('GITHUB_SHA'), run=os.getenv('GITHUB_RUN_ID'), cap=CAP,
                answers=answers, fields=FIELDS)
    prefix = 'TIER' if tiers else 'RANGE'
    print(prefix+'_META '+json.dumps(meta), flush=True)
    with q.image(binary) as tag, q.child(sys.executable, '-m', 'benchmark.query_admission',
                                        '--peer', str(cpus[0])) as peer:
        require(q.read(peer) == b'ready', 'peer')
        os.sched_setaffinity(0, {cpus[1]})
        sequence = tier_schedule() if tiers else schedule()
        for _, trials in itertools.groupby(sequence, key=lambda x: x[0]):
            with q.cohort(tag, cpus[0]) as (apps, ctl, ids):
                q.set_cpus(ids, [cpus[0], cpus[2]])
                name = q.docker('inspect', '--format', '{{.HostConfig.CgroupParent}}', ids[0])
                root, _ = paths(name, ids)
                for b, arm, order, sizes, hints in trials:
                    for p in apps:
                        q.send(p, f'{q.ROWS}\n'.encode())
                    for p in apps:
                        q.query(p, answers[q.ROWS])
                    warm, partial, cold = q.call(ctl, CAP)
                    due = q.clock()+20000
                    q.send(peer, f'{due}\n'.encode())
                    q.wait(due)
                    require(q.call(ctl, 'go') == 1, 'thaw')
                    thaw = q.clock()-due
                    scans, decisions = execute(apps, order, sizes, arm, hints, answers,
                                               due, lambda: q.snapshot(root))
                    last = max(s[7] for s in scans)
                    q.send(peer, f'{due+last}\n'.encode())
                    end = q.call(ctl, 'finish')
                    count, tail = json.loads(q.read(peer))
                    require(not any(x[3] or x[5] or x[6] for x in (warm, cold, end)), 'swap/OOM')
                    row = [b, arm, order, sizes, hints, warm, partial, cold,
                           thaw, scans, decisions, end, count, tail]
                    print(prefix+'_ROW '+json.dumps(row, separators=(',', ':')), flush=True)


if __name__ == '__main__':
    run(sys.argv[1], '--tiers' in sys.argv)
