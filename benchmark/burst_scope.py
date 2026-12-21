"""Bounded helper for one private, random Docker slice on a disposable VM."""
import errno
import json
from pathlib import Path
import re
import sys
import time

MIB = 1 << 20
N = 6
CAPS = (384, 208)


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def number(path):
    return int(path.read_text())


def stats(path):
    return {key: int(value) for key, value in
            (line.split() for line in path.read_text().splitlines())}


def paths(name, ids):
    require(re.fullmatch(r'axiomwave[0-9a-f]{32}\.slice', name), 'bad slice')
    require(len(ids) == len(set(ids)) == N and
            all(re.fullmatch('[a-f0-9]{64}', cid) for cid in ids), 'bad member ids')
    root = Path('/sys/fs/cgroup') / name
    return root, [root / f'docker-{cid}.scope' for cid in ids]


def verify(root, members):
    require(not (root / 'cgroup.procs').read_text().strip() and
            {p for p in root.iterdir() if p.is_dir()} == set(members), 'foreign group')
    for member in members:
        pids = (member / 'cgroup.procs').read_text().split()
        require(len(pids) == 1 and pids[0].isdigit(), 'wrong process count')
        proc = Path('/proc') / pids[0]
        require((proc / 'cmdline').read_bytes() == b'/worker\0'
                and (proc / 'cgroup').read_text().strip() ==
                f'0::/{root.name}/{member.name}', 'worker identity')
        require(number(member / 'memory.max') == 96*MIB
                and number(member / 'memory.swap.max') == 0, 'unexpected child limits')


def freeze(root, enabled):
    (root / 'cgroup.freeze').write_text(str(int(enabled)))
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline:
        if stats(root / 'cgroup.events')['frozen'] == int(enabled):
            return
        time.sleep(.0003)
    raise RuntimeError('freezer timeout')


def snapshot(root):
    mem = stats(root / 'memory.stat')
    ev = stats(root / 'memory.events')
    return [number(root / 'memory.current'), mem['anon'], mem['file'],
            number(root / 'memory.swap.current'), ev['max'], ev['oom'],
            ev['oom_kill'], mem['pgmajfault']]


def prepare(root, members, cap):
    require(cap in CAPS, 'bad budget')
    initial = snapshot(root)
    require(initial[0] >= 276*MIB and initial[1] <= 160*MIB, 'unexpected warm set')
    freeze(root, True)
    partial = 0
    for member in members:
        try:
            (member / 'memory.reclaim').write_text(f'{24*MIB} swappiness=0')
        except OSError as exc:
            if exc.errno != errno.EAGAIN:
                raise
            partial += 1
    (root / 'memory.max').write_text(str(cap*MIB))
    require(number(root / 'memory.max') == cap*MIB, 'budget not applied')
    time.sleep(.04)
    return [initial, partial, snapshot(root)]


def run(name, ids):
    root, members = paths(name, ids)
    verify(root, members)
    limit = root / 'memory.max'
    require(limit.read_text().strip() == 'max' and
            stats(root / 'cgroup.events')['frozen'] == 0, 'not a fresh slice')
    state = 'warm'
    print('ready', flush=True)
    try:
        for line in sys.stdin:
            op = line.strip()
            verify(root, members)
            if op in ('208', '384') and state == 'warm':
                result = prepare(root, members, int(op))
                state = 'cold'
            elif op == 'go' and state == 'cold':
                freeze(root, False)
                result = 1
                state = 'active'
            elif op == 'finish' and state == 'active':
                result = snapshot(root)
                limit.write_text('max')
                state = 'warm'
            elif op == 'end' and state == 'warm':
                break
            else:
                raise ValueError('unexpected operation')
            print(json.dumps(result), flush=True)
    finally:
        limit.write_text('max')
        freeze(root, False)


if __name__ == '__main__':
    run(sys.argv[1], sys.argv[2:])
