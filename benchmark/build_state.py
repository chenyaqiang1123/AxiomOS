"""Process-local object reuse for one trusted native test in a fixed toolchain."""
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import random
from statistics import median
import subprocess
import tempfile
from time import monotonic_ns

ROOT = Path(__file__).resolve().parents[1]
ARMS = ('direct', 'lru', 'gdsf', 'gated', 'aged', 'value')
TRACES = {'stay': 'ABABABCDCDCD', 'return': 'ABABABCDABAB'}
BLOCKS, SEED, DECAY = 8, 708, 4
FLAGS = ('-std=c11', '-Wall', '-Wextra', '-Werror')


def require(test, msg):
    if not test:
        raise RuntimeError(msg)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def schedule(blocks=BLOCKS):
    rng = random.Random(SEED)
    for b in range(blocks):
        for name in rng.sample(list(TRACES), len(TRACES)):
            for arm in rng.sample(ARMS, len(ARMS)):
                yield b, name, arm


def key(scope, toolchain, flags, preprocessed):
    return digest(json.dumps([scope, toolchain, flags, digest(preprocessed)]).encode())


class Store:
    """Only immutable blobs built inside this trial. Costs are frozen calibration times."""
    def __init__(self, arm, budget):
        require(arm in ARMS and budget > 0, 'invalid policy or capacity')
        self.arm, self.budget = arm, budget
        self.objects, self.history, self.credit = {}, {}, {}
        self.tick = self.used = self.peak = self.floor = 0

    def value(self, k):
        _, aged, last, cost = self.history[k]
        return cost * aged * math.exp((last-self.tick)/DECAY)

    def lookup(self, k, cost):
        require(cost > 0, 'invalid cost')
        self.tick += 1
        hits, aged, last, _ = self.history.get(k, (0, 0, 0, cost))
        self.history[k] = (hits+1, 1+aged*math.exp((last-self.tick)/DECAY), self.tick, cost)
        if k not in self.objects:
            return None
        data, checksum = self.objects[k]
        require(digest(data) == checksum, 'damaged object')
        self.credit[k] = self.floor + (hits+1)*cost/len(data)
        return data

    def rank(self, k):
        last = self.history[k][2]
        if self.arm == 'lru':
            return last, last
        if self.arm in ('aged', 'value'):
            return self.value(k)/len(self.objects[k][0]), last
        return self.credit[k], last

    def offer(self, k, blob):
        require(k in self.history and k not in self.objects and len(blob) > 0, 'invalid offer')
        need = self.used + len(blob) - self.budget
        if len(blob) > self.budget:
            return False
        victims = []
        for v in sorted(self.objects, key=self.rank):
            if need <= 0:
                break
            victims.append(v)
            need -= len(self.objects[v][0])
        if (victims and self.arm in ('gated', 'value')
                and self.value(k) <= sum(self.value(v) for v in victims)):
            return False
        for v in victims:
            self.floor = self.credit.pop(v)
            self.used -= len(self.objects.pop(v)[0])
        count, _, _, cost = self.history[k]
        self.objects[k] = (blob, digest(blob))
        self.credit[k] = self.floor + count*cost/len(blob)
        self.used += len(blob)
        self.peak = max(self.peak, self.used)
        require(self.used <= self.budget, 'capacity exceeded')
        return True


def now():
    return monotonic_ns() // 1000


def command(folder, *args):
    return subprocess.check_output(args, cwd=folder, timeout=15)


def variant(letter):
    require(letter in tuple('ABCD'), 'unknown configuration')
    return (1000000 if letter in 'AB' else 2000000), (*FLAGS, '-O0' if letter in 'AC' else '-O2')


def prepare(folder):
    src = (ROOT/'kernel/test_policy.c').read_text()
    policy = (ROOT/'kernel/policy.h').read_text()
    require(src.count('1000000ULL') == policy.count('1000000ULL') == 1, 'fixture changed')
    src = src.replace('1000000ULL', 'EXPECTED_WAIT').replace('    puts(',
              '    printf("%llu\\n", axiom_slice(3));\n    puts(')
    (folder/'test.c').write_text(src)
    return policy


def select_header(folder, policy, wait):
    value = f'{wait}ULL'
    (folder/'policy.h').write_text(f'#define EXPECTED_WAIT {value}\n' +
                                   policy.replace('1000000ULL', value))


def compile_one(folder, flags, source):
    command(folder, 'cc', *flags, '-c', source, '-o', 'test.o')
    return (folder/'test.o').read_bytes()


def verify(folder, wait):
    command(folder, 'cc', 'test.o', '-o', 'probe')
    require(command(folder, './probe') ==
            f'{wait}\n5 policy assertions passed (native C, not BPF)\n'.encode(), 'wrong result')


def calibrate(folder, policy):
    refs = {}
    for letter in 'ABCD':
        wait, flags = variant(letter)
        select_header(folder, policy, wait)
        times = []
        for _ in range(3):
            start = now()
            obj = compile_one(folder, flags, 'test.c')
            times.append(now()-start)
            verify(folder, wait)
        refs[letter] = dict(size=len(obj), sha=digest(obj), costs=times)
    return refs


def trial(folder, policy, meta, name, arm, *, hold_two=False):
    require(not hold_two or arm == 'lru', 'hold requires LRU')
    cache = Store(arm, meta['budget'])
    steps = []
    for step, letter in enumerate(TRACES[name]):
        wait, flags = variant(letter)
        ref = meta['refs'][letter]
        select_header(folder, policy, wait)
        for path in ('test.o', 'test.i', 'probe'):
            (folder/path).unlink(missing_ok=True)
        start = now()
        status = 'D'
        if arm == 'direct':
            obj = compile_one(folder, flags, 'test.c')
        else:
            command(folder, 'cc', *flags, '-E', 'test.c', '-o', 'test.i')
            k = key('lab', meta['compiler'], flags, (folder/'test.i').read_bytes())
            obj = cache.lookup(k, median(ref['costs']))
            if obj is None:
                obj = compile_one(folder, flags, 'test.i')
                if hold_two and step in (6, 7):
                    status = 'B'
                else:
                    status = 'M' if cache.offer(k, obj) else 'B'
            else:
                (folder/'test.o').write_bytes(obj)
                status = 'H'
        require(digest(obj) == ref['sha'], 'differs from clean build')
        ready = now()
        verify(folder, wait)
        steps.append([status, ready-start, now()-start, cache.used])
    return dict(steps=steps, peak=cache.peak)


def run(*, followup=False):
    require(os.geteuid() != 0, 'use an ordinary user')
    with tempfile.TemporaryDirectory() as path:
        folder = Path(path)
        policy = prepare(folder)
        refs = calibrate(folder, policy)
        sizes = sorted(v['size'] for v in refs.values())
        budget = sum(sizes[-2:])
        require(budget < sum(sizes[:3]), 'expected capacity for any two, never three')
        meta = dict(arch=platform.machine(), kernel=platform.release(), python=platform.python_version(),
                    compiler=command(folder, 'cc', '--version').decode().splitlines()[0],
                    budget=budget, refs=refs)
        print('BUILD_META ' + json.dumps(meta), flush=True)
        if followup:
            rng = random.Random(709)
            for block in range(12):
                for name in rng.sample(list(TRACES), len(TRACES)):
                    for hold in rng.sample([False, True], 2):
                        data = trial(folder, policy, meta, name, 'lru', hold_two=hold)
                        row = dict(block=block, trace=name, hold=hold, **data)
                        print('HOLD_ROW ' + json.dumps(row, separators=(',', ':')), flush=True)
            return
        for block, name, arm in schedule():
            row = dict(block=block, trace=name, arm=arm, **trial(folder, policy, meta, name, arm))
            print('BUILD_ROW ' + json.dumps(row, separators=(',', ':')), flush=True)


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--followup', action='store_true')
    run(followup=parser.parse_args().followup)
