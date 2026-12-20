"""Measure frozen-container recovery. Use only on a disposable Linux Docker host."""
from contextlib import contextmanager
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

from benchmark.box_control import FULL, HOT, MIB, now, require

ARMS = ('live', 'freeze', 'demand', 'at_return', 'early_full', 'early_hot')
BLOCKS, SEED = 12, 1010
WAIT, LEAD = 400000, 80000
HELPER = Path(__file__).with_name('box_control.py')


SECOND = ('demand', 'early_full', 'early_hot', 'early_wrong', 'stage_hot', 'stage_wrong')


def second_schedule():
    rng = random.Random(1011)
    for b in range(BLOCKS):
        for arm in rng.sample(SECOND, len(SECOND)):
            yield b, arm


def schedule():
    rng = random.Random(SEED)
    for b in range(BLOCKS):
        for arm in rng.sample(ARMS, len(ARMS)):
            yield b, arm


def docker(*args, payload=None):
    return subprocess.check_output(['docker', *args], input=payload, timeout=40).decode().strip()


@contextmanager
def image(binary):
    tag = 'axiom-local-' + uuid.uuid4().hex
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w') as tf:
        tf.add(binary, arcname='worker', recursive=False)
        work = tarfile.TarInfo('work')
        work.uid = work.gid = 65534
        work.type = tarfile.DIRTYPE
        work.mode = 0o700
        tf.addfile(work)
    docker('import', '-', tag, payload=buf.getvalue())
    try:
        yield tag
    finally:
        docker('image', 'rm', tag)


def put(proc, data):
    proc.stdin.write(data)
    proc.stdin.flush()


def get(proc):
    require(select.select([proc.stdout], [], [], 12)[0], 'response timeout')
    data = proc.stdout.readline()
    require(data, 'worker or helper failed')
    return data.strip()


def rpc(proc, op):
    put(proc, (op + '\n').encode())
    return json.loads(get(proc))


@contextmanager
def child(args):
    with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as p:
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
def container(tag):
    cid = docker('create', '-i', '--pull=never', '--network=none', '--user=65534:65534',
                 '--cap-drop=ALL', '--pids-limit=4', '--security-opt=no-new-privileges',
                 '--memory=192m', '--memory-swap=256m', '--workdir=/work', tag, '/worker')
    require(re.fullmatch('[a-f0-9]{64}', cid), 'bad docker id')
    try:
        with child(['docker', 'start', '-ai', cid]) as app:
            maps = [str(int(x)) for x in get(app).split()]
            pid = docker('inspect', '--format', '{{.State.Pid}}', cid)
            with child(['sudo', '-n', '/usr/bin/python3', '-I', '-S', str(HELPER),
                        cid, pid, *maps]) as ctl:
                require(get(ctl) == b'ready', 'helper startup')
                yield app, ctl
                put(ctl, b'end\n')
                require(ctl.wait(timeout=5) == 0, 'control exit')
            put(app, b'q')
            require(app.wait(timeout=5) == 0, 'worker exit')
    finally:
        docker('rm', '-f', cid)


def scan(app, hot, record=None):
    put(app, b'm' if record is not None else b'h' if hot else b'f')
    fields = list(map(int, get(app).split()))
    if record is not None:
        record['resident'] = fields[:2]
        fields = fields[2:]
    size, start, end, minor, major = fields
    require(size == 2*(HOT if hot else FULL) and end >= start, 'bad result')
    return [start, end, minor, major]


def until(t):
    if (delay := t-now()) > 0:
        time.sleep(delay/1e6)


def trial(tag, block, arm, second=False):
    with container(tag) as (app, ctl):
        scan(app, False)
        before = rpc(ctl, 'read')[1]
        require(before[0] >= 46*MIB, 'cold initial state')
        t = now()
        frozen = arm != 'live'
        freeze = rpc(ctl, 'freeze')[0] if frozen else 0
        reclaim, status = (rpc(ctl, 'reclaim') if arm not in ('live', 'freeze') else (0, 0))
        until(t + WAIT - LEAD)
        pre = rpc(ctl, 'read')[1]
        pre_at = now()-t
        aid = advise = count = 0
        if arm.startswith(('early_', 'stage_')):
            aid = now()-t
            advise, count = rpc(ctl, arm.split('_')[1])
        until(t + WAIT - 2000)
        due = rpc(ctl, 'read')[1]
        due_at = now()-t
        until(t + WAIT)
        fired = now()-t
        if arm == 'at_return':
            aid = fired
            advise, count = rpc(ctl, 'full')
        thaw = rpc(ctl, 'thaw')[0] if frozen else 0
        more = {}
        hot = scan(app, True, more if second else None)
        reply = now()-t
        if arm.startswith('stage_'):
            more['rest_us'], more['rest_bytes'] = rpc(ctl, 'rest')
        final = scan(app, False)
        complete = now()-t
        after = rpc(ctl, 'read')[1]
        for data in (hot, final):
            data[0] -= t
            data[1] -= t
        return dict(b=block, arm=arm, before=before, pre=pre, due=due, after=after,
                    freeze=freeze, reclaim=reclaim, status=status, pre_at=pre_at,
                    aid=aid, advise=advise, count=count, due_at=due_at, fired=fired,
                    thaw=thaw, hot=hot, reply=reply, final=final, complete=complete, **more)


def run(binary, second=False):
    swap = int(Path('/proc/meminfo').read_text().split('SwapFree:')[1].split()[0])
    require(swap >= 256*1024, 'requires existing swap, leaving host unchanged')
    meta = dict(arch=platform.machine(), kernel=platform.release(), free_swap_kib=swap,
                docker=docker('info', '--format', '{{.ServerVersion}} {{.CgroupVersion}} {{.Driver}}'),
                sha=os.getenv('GITHUB_SHA'), run=os.getenv('GITHUB_RUN_ID'))
    print('BOX_META ' + json.dumps(meta), flush=True)
    with image(binary) as tag:
        for args in (second_schedule() if second else schedule()):
            row = trial(tag, *args, second=second)
            print('BOX_ROW ' + json.dumps(row, separators=(',', ':')), flush=True)


if __name__ == '__main__':
    run(sys.argv[1], second='--staged' in sys.argv)
