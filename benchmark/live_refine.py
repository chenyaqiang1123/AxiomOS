"""Online interval refinement over a per-wave local sequenced-packet channel."""
import base64
from contextlib import contextmanager
import itertools
import json
import os
import platform
import random
import select
import socket
import struct
import subprocess
import sys
import time
import zlib

from benchmark.range_hints import CAP, answers_for, paths, q, require

SEED, BLOCKS = 1414, 16
SCALES = (4, 6, 7, 8)
ARMS = ('wait', 'exact', 'tier', 'ask', 'plain', 'exact_cost', 'ask_cost', 'drop')
FIELDS = ('block', 'arm', 'order', 'sizes', 'warm', 'partial', 'cold', 'thaw',
          'initial', 'scans', 'decisions', 'end', 'count', 'tail')
BINS = ((1, 512), (513, 1536), (1537, q.ROWS-1))
POINTS = (384, 1280, 2560)
BATCH, CLASS = 6, 7
TIMEOUT_US, UNIT_US = 8000, 500


SWEEP_SEED = 1415
COSTS = (0, 100, 250, 500)
SWEEP = tuple(f'{mode}_{cost}' for cost in COSTS for mode in ('exact', 'ask'))


def unit(arm):
    if arm in SWEEP:
        return int(arm.split('_')[1])
    return UNIT_US if arm.endswith('_cost') else 0


def schedule(sweep=False):
    arms = SWEEP if sweep else ARMS
    rng = random.Random(SWEEP_SEED if sweep else SEED)
    # Alternate scale assignments between the two complete eight-position squares.
    layout = [(start, SCALES[(start+2*rep) % 4]) for rep in range(2) for start in range(8)]
    rng.shuffle(layout)
    for b, (start, scale) in enumerate(layout):
        sizes = rng.sample([n*scale//8 for n in q.RANGES], q.N)
        order = rng.sample(range(q.N), q.N)
        yield b, 'initial', order, sizes
        for step in (0, 1, 7, 2, 6, 3, 5, 4):
            yield b, arms[(start+step) % len(arms)], order, sizes


def serve(channel, sizes, arm):
    channel.sendall(b'R')
    while request := channel.recv(16):
        require(len(request) == 1 and request[0] <= CLASS, 'invalid request')
        k = request[0]
        if k == CLASS:
            code = sum(((n > 512)+(n > 1536)) << (2*i) for i, n in enumerate(sizes))
            reply = struct.pack('!H', code)
        elif arm == 'drop':
            continue
        else:
            values = sizes if k == BATCH else [sizes[k]]
            if unit(arm):
                time.sleep(unit(arm)*len(values)/1e6)
            reply = struct.pack('!'+len(values)*'H', *values)
        try:
            channel.sendall(reply)
        except (BrokenPipeError, ConnectionResetError):
            break


@contextmanager
def provider(sizes, arm, cpu):
    # No outstanding packet or cached precise answer can leak into a later wave.
    client, server = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    with client, server:
        fd = server.fileno()
        args = [sys.executable, '-m', 'benchmark.live_refine', '--provider', str(fd),
                str(cpu), arm, *map(str, sizes)]
        with subprocess.Popen(args, pass_fds=(fd,)) as p:
            server.close()
            try:
                client.settimeout(5)
                require(client.recv(16) == b'R', 'provider handshake')
                client.settimeout(TIMEOUT_US/1e6)
                yield client
            finally:
                client.close()
                try:
                    p.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()
                    raise
            require(p.returncode == 0, 'provider exit')


def exchange(channel, key):
    start = q.clock()
    try:
        channel.sendall(bytes([key]))
        reply = channel.recv(64)
    except TimeoutError:
        return [key, q.clock()-start, []]
    require(len(reply) == (12 if key == BATCH else 2), 'bad packet')
    values = list(struct.unpack('!'+'H'*(len(reply)//2), reply))
    return [key, q.clock()-start, values]


class Policy:
    """No access to SQL parameters. Cache only replies from the current wave."""
    def __init__(self, arm, channel):
        require(arm in ('initial', *ARMS, *SWEEP), 'bad arm')
        self.arm, self.channel = arm, channel
        self.initial = []
        self.bounds = [(1, q.ROWS-1)]*q.N
        self.stopped = arm == 'wait'
        if arm in ('initial', 'wait', 'plain'):
            return
        key = BATCH if arm.startswith('exact') else CLASS
        self.initial = exchange(channel, key)
        values = self.initial[2]
        if not values:
            self.stopped = True
        elif key == BATCH:
            require(all(0 < v < q.ROWS for v in values), 'invalid exact range')
            self.bounds = [(v, v) for v in values]
        else:
            ids = [(values[0] >> (2*i)) & 3 for i in range(q.N)]
            require(values[0] < 4096 and max(ids) <= 2, 'invalid class code')
            self.bounds = ([(POINTS[j], POINTS[j]) for j in ids] if arm == 'tier'
                           else [BINS[j] for j in ids])

    def decide(self, pending, active, queued, observe):
        trace = []
        while True:
            current, events = observe()
            trace.append([current, events])
            if not pending or self.arm == 'initial':
                return queued, trace
            if self.stopped:
                return 0, trace
            def capacity(side):
                rows = sum(self.bounds[i][side] for i in pending)
                slots = ((CAP*q.MIB-current)//4096-rows)//q.ROWS - active
                return max(0, min(queued, slots))
            count = capacity(0)
            if count == capacity(1):
                return count, trace
            i = max(pending, key=lambda j: (self.bounds[j][1]-self.bounds[j][0], -j))
            request = exchange(self.channel, i)
            trace[-1].append(request)
            if not request[2]:
                self.stopped = True
                return 0, trace
            v = request[2][0]
            require(self.bounds[i][0] <= v <= self.bounds[i][1], 'out-of-class answer')
            self.bounds[i] = (v, v)
            # Read fresh memory usage before releasing anything after a round trip.


def execute(apps, order, sizes, policy, answers, due, observe):
    scans, decisions = [[] for _ in apps], []
    waiting, active, backlog = {}, set(), []
    pending = set(order)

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
                count, trace = policy.decide(pending, len(active), len(backlog), observe)
                for _ in range(count):
                    j = backlog.pop(0)
                    launch(j, q.ROWS)
                    active.add(j)
                decisions.append([i, count, trace])
    require(not (pending or backlog or active), 'unfinished work')
    return scans, decisions


def wave(apps, ctl, root, peer, trial, answers, cpu):
    b, arm, order, sizes = trial
    with provider(sizes, arm, cpu) as channel:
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
        policy = Policy(arm, channel)
        scans, decisions = execute(apps, order, sizes, policy, answers, due, lambda: q.snapshot(root))
        last = max(s[7] for s in scans)
        q.send(peer, f'{due+last}\n'.encode())
        end = q.call(ctl, 'finish')
        count, tail = json.loads(q.read(peer))
        require(not any(x[3] or x[5] or x[6] for x in (warm, cold, end)), 'swap/OOM')
        return [b, arm, order, sizes, warm, partial, cold, thaw, policy.initial,
                scans, decisions, end, count, tail]


def run(binary, sweep=False):
    cpus = sorted(os.sched_getaffinity(0))
    info = q.docker('info', '--format', '{{.ServerVersion}} {{.CgroupVersion}} {{.CgroupDriver}}')
    require(len(cpus) >= 4 and info.endswith(' 2 systemd'), 'need 4 CPUs and cgroup v2')
    answers = answers_for(True)
    meta = dict(arch=platform.machine(), kernel=platform.release(), cpus=cpus, docker=info,
                sha=os.getenv('GITHUB_SHA'), run=os.getenv('GITHUB_RUN_ID'), cap=CAP,
                timeout=TIMEOUT_US, unit=UNIT_US, answers=answers, fields=FIELDS)
    prefix = 'SWEEP' if sweep else 'LIVE'
    if sweep:
        meta['costs'] = COSTS
    print(prefix+'_META '+json.dumps(meta), flush=True)
    with q.image(binary) as tag, q.child(sys.executable, '-m', 'benchmark.query_admission',
                                        '--peer', str(cpus[0])) as peer:
        require(q.read(peer) == b'ready', 'peer')
        os.sched_setaffinity(0, {cpus[1]})
        for _, trials in itertools.groupby(schedule(sweep), key=lambda x: x[0]):
            with q.cohort(tag, cpus[0]) as (apps, ctl, ids):
                q.set_cpus(ids, [cpus[0], cpus[2]])
                name = q.docker('inspect', '--format', '{{.HostConfig.CgroupParent}}', ids[0])
                root, _ = paths(name, ids)
                rows = [wave(apps, ctl, root, peer, t, answers, cpus[3]) for t in trials]
                packed = zlib.compress(json.dumps(rows, separators=(',', ':')).encode())
                print(prefix+'_GROUP '+base64.b64encode(packed).decode(), flush=True)


if __name__ == '__main__':
    if sys.argv[1] == '--provider':
        os.sched_setaffinity(0, {int(sys.argv[3])})
        with socket.socket(fileno=int(sys.argv[2])) as channel:
            serve(channel, list(map(int, sys.argv[5:])), sys.argv[4])
    else:
        run(sys.argv[1], '--sweep' in sys.argv)
