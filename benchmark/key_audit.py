"""Test line-number normalization in a bounded, verified C build fixture only."""
import json
import os
from pathlib import Path
import platform
import random
import re
import sys
import tempfile

from benchmark.build_density import (FLAGS, UNITS, clock, compile_one, digest, emit,
                                     execute, link, preprocess, require)
from benchmark.build_history import History, PIN, N, WARM, clear, materialize

ENDS = {'recent': PIN, 'earlier': 'a85897151b7b3fe1c2a55f71a4357569fd113c73'}
ARMS = ('strict', 'candidate')
MARKER = re.compile(rb'^# [0-9]+(?= ")', re.MULTILINE)
BLANK = re.compile(rb'^[ \t]*\n', re.MULTILINE)
SENSITIVE = re.compile(rb'__builtin_(?:LINE|FILE|COLUMN|source_location)')


def memo_schedule():
    arms = (*ARMS, 'memo')
    for block, offset in enumerate(random.Random(1819).sample(range(3), 3)):
        for j in range(3):
            yield block, arms[(j+offset) % 3]


def schedule():
    for block, start in enumerate(random.Random(1818).sample([0, 0, 1, 1], 4)):
        for arm in (ARMS[start], ARMS[1-start]):
            yield block, arm


def normalized(raw):
    return BLANK.sub(b'', MARKER.sub(b'# @', raw))


def candidate(unit, compiler, strict, raw, flags=FLAGS):
    if flags != ('-O1', '-fPIC') or SENSITIVE.search(raw):
        return strict
    prefix = json.dumps([unit, flags, compiler]).encode()
    return digest(prefix+b'\0candidate\0'+normalized(raw))


def probes(root, compiler):
    src = root/'probes'
    src.mkdir()
    records = []
    for sensitive in (False, True):
        rows = []
        for line in (11, 42):
            expr = '__builtin_LINE()' if sensitive else '1'
            body = f'#line {line} "probe.c"\nint value(void) {{ return {expr}; }}\n'
            (src/'probe.c').write_text(body)
            key, raw = preprocess(src, 'probe', compiler)
            alt = candidate('probe', compiler, key, raw)
            dest = src/'probe.o'
            compile_one(src, 'probe', dest)
            rows.append([key, digest(normalized(raw)), alt, digest(dest.read_bytes())])
        equal = [a == b for a,b in zip(*rows)]
        require(equal == [False, True, not sensitive, not sensitive], 'unexpected probe')
        records.append(rows)
    return records


def prepare(src, work, compiler, seen):
    refs = []
    for unit in UNITS:
        key, raw = preprocess(src, unit, compiler)
        alt = candidate(unit, compiler, key, raw)
        dest = work/(unit+'.o')
        compile_one(src, unit, dest)
        data = dest.read_bytes()
        sha = digest(data)
        for k in (key, alt):
            require(seen.setdefault(k, sha) == sha, 'same key, different output')
        refs.append([key, alt, len(data), sha])
    return refs, link(work)


class LastKey:
    def __init__(self):
        self.pairs = {}
        self.computations = 0

    def select(self, unit, compiler, strict, raw):
        last = self.pairs.get(unit)
        if last is not None and strict == last[0]:
            return last[1]
        alt = candidate(unit, compiler, strict, raw)
        self.pairs[unit] = strict, alt
        self.computations += 1
        return alt


def build(src, work, compiler, arm, cache, refs, lib, memo=None):
    samples = []
    start = clock()
    for unit, (expected, other, size, sha) in zip(UNITS, refs):
        dest = work/(unit+'.o')
        key, raw = preprocess(src, unit, compiler)
        require(key == expected, 'input drift')
        if arm != 'strict':
            pick = memo.select if arm == 'memo' else candidate
            key = pick(unit, compiler, key, raw)
            require(key == other, 'candidate drift')
        data = cache.lookup(key)
        us = 0
        if data is None:
            before = clock()
            compile_one(src, unit, dest, raw)
            us = clock()-before
            require(us > 0, 'bad timing')
            data = dest.read_bytes()
            cache.insert(key, data, us)
        else:
            dest.write_bytes(data)
        require(len(data) == size and digest(data) == sha, 'object mismatch')
        samples.append([us, cache.used])
    require(link(work) == lib, 'library mismatch')
    return clock()-start, samples


def run(repo, window, follow=False):
    revs = execute(repo, 'git', 'rev-list', '--first-parent', '--max-count=64', PIN)
    chain = revs.decode().splitlines()[::-1]
    require(len(chain) == len(set(chain)) == 64 and chain[31] == ENDS['earlier']
            and chain[-1] == PIN and window in ENDS, 'wrong upstream history')
    chain = chain[:N] if window == 'earlier' else chain[N:]
    compiler = execute(repo, 'cc', '--version').decode().splitlines()[0]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        work = root/'objects'
        work.mkdir()
        controls = probes(root, compiler)
        seen, blobs, refs, index = {}, {}, {}, {}
        for rev in chain:
            src = root/rev
            materialize(repo, rev, src, blobs)
            clear(work)
            objects, lib = refs[rev] = prepare(src, work, compiler, seen)
            ids = []
            for entry in objects:
                if entry[0] not in index:
                    index[entry[0]] = len(index)
                    emit('KEY_OBJ', [len(index)-1, *entry])
                ids.append(index[entry[0]])
            emit('KEY_REV', [rev, ids, lib])
        limit = sum(x[2] for x in refs[chain[0]][0])*55//100
        emit('KEY_META', dict(window=window, arch=platform.machine(), kernel=platform.release(),
             compiler=compiler, cpus=sorted(os.sched_getaffinity(0)), budget=limit, probes=controls,
             sha=os.getenv('GITHUB_SHA'), run=os.getenv('GITHUB_RUN_ID')))
        for block, arm in (memo_schedule() if follow else schedule()):
            memo = LastKey()
            cache = History('retire_freq', limit)
            for i, rev in enumerate(chain):
                clear(work)
                elapsed, samples = build(root/rev, work, compiler, arm, cache, *refs[rev], memo)
                row = [block, arm, i, elapsed, samples]
                if follow:
                    row.append(memo.computations)
                emit('KEY_ROW', row)


if __name__ == '__main__':
    run(Path(sys.argv[1]).resolve(), sys.argv[2], '--memo' in sys.argv)
