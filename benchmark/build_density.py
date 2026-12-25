"""Time serial rebuilds of a pinned zlib subset. Never execute upstream artifacts."""
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import random
import subprocess
import sys
import tempfile
import time

REVS = {'A': '09155eaa2f9270dc4ed1fa13e2b4b2613e6e4851',
        'B': '51b7f2abdade71cd9bb0e7a373ef2610ec6f9daf'}
UNITS = ('adler32', 'crc32', 'infback', 'inffast', 'inflate', 'inftrees', 'uncompr', 'zutil')
FLAGS = ('-O1', '-fPIC')
ARMS = ('direct', 'lru', 'freq', 'cost')
FOLLOW = ('rollback_freq', 'rollback_cost', 'subset_freq', 'subset_cost')
TRACE = 'AABABB'
SEED = 1616


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def schedule(follow=False):
    arms = FOLLOW if follow else ARMS
    rng = random.Random(SEED+int(follow))
    for group in range(2):
        for i, offset in enumerate(rng.sample(range(4), 4)):
            for j in (0, 1, 3, 2):
                yield group*4+i, arms[(j+offset) % 4]


class Cache:
    def __init__(self, arm, limit):
        require(arm in ARMS[1:] and limit > 0, 'invalid cache')
        self.arm, self.limit = arm, limit
        self.counts = Counter()
        self.first = {}
        self.recent = {}
        self.items = {}
        self.tick = self.used = 0

    def lookup(self, key):
        self.tick += 1
        self.recent[key] = self.tick
        self.counts[key] += 1
        return self.items.get(key)

    def priority(self, key):
        if self.arm == 'lru':
            return self.recent[key]
        factor = self.first[key] if self.arm == 'cost' else 1
        return self.counts[key]*factor/len(self.items[key]), self.recent[key]

    def insert(self, key, payload, us):
        require(key not in self.items and self.counts[key] and us > 0 and len(payload), 'bad insert')
        self.first.setdefault(key, us)
        self.items[key] = payload
        self.used += len(payload)
        while self.used > self.limit:
            victim = min(self.items, key=self.priority)
            self.used -= len(self.items.pop(victim))
        require(0 <= self.used <= self.limit, 'budget exceeded')


class Admission(Cache):
    def __init__(self, arm, limit):
        require(arm in FOLLOW, 'unknown policy')
        self.method, score = arm.split('_')
        super().__init__(score, limit)

    def insert(self, key, payload, us):
        if self.method == 'rollback':
            old, occupancy = self.items.copy(), self.used
            super().insert(key, payload, us)
            if key not in self.items:
                self.items, self.used = old, occupancy
            return
        require(key not in self.items and self.counts[key] and us > 0 and len(payload), 'bad insert')
        self.first.setdefault(key, us)
        self.items[key] = payload
        self.used += len(payload)
        if self.used <= self.limit:
            return
        # Higher bits correspond to more recent objects. Restrict exhaustive
        # enumeration to this small, fixed experiment.
        keys = sorted(self.items, key=self.recent.get)
        require(len(keys) <= 16, 'subset too large')
        scores = [self.counts[k]*(self.first[k] if self.arm == 'cost' else 1) for k in keys]
        best = (0, 0)
        for mask in range(1, 1 << len(keys)):
            size = score = 0
            for i, k in enumerate(keys):
                if mask & (1 << i):
                    size += len(self.items[k])
                    score += scores[i]
            if size <= self.limit:
                best = max(best, (score, mask))
        self.items = {k: self.items[k] for i,k in enumerate(keys) if best[1] & (1 << i)}
        self.used = sum(map(len, self.items.values()))
        require(self.used <= self.limit, 'over budget')


def digest(data):
    return sha256(data).hexdigest()


def clock():
    return time.monotonic_ns() // 1000


def execute(cwd, *args, data=None):
    return subprocess.check_output(args, cwd=cwd, input=data, timeout=45)


def preprocess(src, unit, compiler):
    raw = execute(src, 'cc', *FLAGS, '-E', unit+'.c')
    key = digest(json.dumps([unit, FLAGS, compiler]).encode()+b'\0'+raw)
    return key, raw


def compile_one(src, unit, dest, raw=None):
    args = (unit+'.c',) if raw is None else ('-x', 'cpp-output', '-')
    execute(src, 'cc', *FLAGS, '-c', *args, '-o', dest, data=raw)


def link(work):
    execute(work, 'cc', '-shared', '-Wl,-z,defs', *(u+'.o' for u in UNITS), '-o', 'subset.so')
    return digest((work/'subset.so').read_bytes())


def reference(src, work, compiler):
    refs = []
    for u in UNITS:
        dest = work/(u+'.o')
        key, _ = preprocess(src, u, compiler)
        compile_one(src, u, dest)
        blob = dest.read_bytes()
        refs.append([key, len(blob), digest(blob)])
    return dict(objects=refs, library=link(work))


def request(src, work, compiler, ref, cache):
    samples = []
    start = clock()
    for u, (expected, size, checksum) in zip(UNITS, ref['objects']):
        dest = work/(u+'.o')
        raw = blob = None
        if cache is not None:
            key, raw = preprocess(src, u, compiler)
            require(key == expected, 'input drift')
            blob = cache.lookup(key)
        cost = 0
        if blob is None:
            before = clock()
            compile_one(src, u, dest, raw)
            cost = clock()-before
            require(cost > 0, 'invalid compiler time')
            blob = dest.read_bytes()
            if cache is not None:
                cache.insert(key, blob, cost)
        else:
            dest.write_bytes(blob)
        require(len(blob) == size and digest(blob) == checksum, 'object drift')
        samples.append([cost, cache.used if cache is not None else 0])
    require(link(work) == ref['library'], 'link drift')
    return [clock()-start, samples]


def emit(label, value):
    print(label, json.dumps(value, separators=(',', ':')), flush=True)


def run(root, follow=False):
    sources = {v: (root/v).resolve() for v in REVS}
    for v, src in sources.items():
        require(execute(src, 'git', 'rev-parse', 'HEAD').decode().strip() == REVS[v], 'wrong pin')
        require(not execute(src, 'git', 'status', '--porcelain', '--ignored'), 'dirty source')
    compiler = execute(root, 'cc', '--version').decode().splitlines()[0]
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        refs = {v: reference(s, work, compiler) for v, s in sources.items()}
        budget = sum(x[1] for x in refs['A']['objects'])*55//100
        emit('DENSITY_META', dict(arch=platform.machine(), kernel=platform.release(),
             compiler=compiler, cpus=sorted(os.sched_getaffinity(0)), revs=REVS, refs=refs,
             budget=budget, sha=os.getenv('GITHUB_SHA'), run=os.getenv('GITHUB_RUN_ID')))
        for block, arm in schedule(follow):
            factory = Admission if follow else Cache
            cache = None if arm == 'direct' else factory(arm, budget)
            rows = []
            for v in TRACE:
                for path in work.iterdir():
                    path.unlink()
                rows.append(request(sources[v], work, compiler, refs[v], cache))
            emit('DENSITY_BLOCK', [block, arm, rows])


if __name__ == '__main__':
    run(Path(sys.argv[1]).resolve(), '--follow' in sys.argv)
