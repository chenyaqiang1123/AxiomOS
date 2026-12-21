"""Serial zlib builds over a pinned first-parent history. No upstream execution."""
import os
from pathlib import Path
import platform
import random
import re
import sys
import tempfile

from benchmark.build_density import (Admission, FLAGS, UNITS, emit, execute,
                                     reference, request, require)

PIN = '3a4e51569cbdf19726935cd308e69d395d051935'
N, WARM = 32, 8
ARMS = ('keep_freq', 'retire_freq', 'keep_cost', 'retire_cost')
SEED = 1717


def schedule():
    for block, offset in enumerate(random.Random(SEED).sample(range(4), 4)):
        for step in (0, 1, 3, 2):
            yield block, ARMS[(offset+step) % 4]


class History(Admission):
    def __init__(self, arm, limit):
        require(arm in ARMS, 'unknown history policy')
        super().__init__('rollback_'+arm.split('_')[1], limit)
        self.retire = arm.startswith('retire_')
        self.previous = {}
        self.released = 0

    def lookup(self, key):
        # request() visits the same eight translation units in a fixed order.
        slot = self.tick % len(UNITS)
        old = self.previous.get(slot)
        if self.retire and key != old and old in self.items:
            self.used -= len(self.items.pop(old))
            self.released += 1
        self.previous[slot] = key
        return super().lookup(key)


def commits(repo):
    revs = execute(repo, 'git', 'rev-list', '--first-parent', f'--max-count={N}', PIN)
    chain = revs.decode().splitlines()[::-1]
    require(len(chain) == len(set(chain)) == N and chain[-1] == PIN, 'missing history')
    return chain


def materialize(repo, revision, src, blobs):
    # Only root-level regular C sources and headers. No worktree filters.
    src.mkdir()
    manifest = {}
    for raw in execute(repo, 'git', 'ls-tree', '-z', revision).split(b'\0'):
        if not raw:
            continue
        info, path = raw.split(b'\t', 1)
        if not re.fullmatch(rb'[a-zA-Z0-9_]+\.[ch]', path):
            continue
        mode, kind, oid = info.decode().split()
        require(mode in ('100644', '100755') and kind == 'blob', 'non-file in source')
        name = path.decode()
        if oid not in blobs:
            blobs[oid] = execute(repo, 'git', 'cat-file', 'blob', oid)
        (src/name).write_bytes(blobs[oid])
        manifest[name] = oid
    return manifest


def dependencies(src, manifest):
    deps = []
    for u in UNITS:
        rule = execute(src, 'cc', *FLAGS, '-MM', u+'.c').decode()
        names = sorted(set(rule.split(':', 1)[1].replace(chr(92)+'\n', ' ').split()))
        require(u+'.c' in names and set(names) <= manifest.keys(), 'unexpected dependency')
        deps.append(names)
    return deps


def clear(work):
    for path in work.iterdir():
        path.unlink()


def run(repo):
    chain = commits(repo)
    compiler = execute(repo, 'cc', '--version').decode().splitlines()[0]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        work = root/'objects'
        work.mkdir()
        blobs, refs, objects = {}, {}, {}
        for rev in chain:
            src = root/rev
            manifest = materialize(repo, rev, src, blobs)
            deps = dependencies(src, manifest)
            clear(work)
            refs[rev] = ref = reference(src, work, compiler)
            ids = []
            for key, size, checksum in ref['objects']:
                if key not in objects:
                    objects[key] = (len(objects), size, checksum)
                    emit('HIST_OBJ', [len(objects)-1, key, size, checksum])
                idx, n, sha = objects[key]
                require((n, sha) == (size, checksum), 'unstable reference')
                ids.append(idx)
            used = sorted(set().union(*deps))
            emit('HIST_REV', [rev, ids, ref['library'], {k: manifest[k] for k in used}, deps])
        budget = sum(x[1] for x in refs[chain[0]]['objects'])*55//100
        emit('HIST_META', dict(arch=platform.machine(), kernel=platform.release(),
             compiler=compiler, cpus=sorted(os.sched_getaffinity(0)), budget=budget,
             sha=os.getenv('GITHUB_SHA'), run=os.getenv('GITHUB_RUN_ID')))
        for block, arm in schedule():
            cache = History(arm, budget)
            for i, rev in enumerate(chain):
                clear(work)
                elapsed, samples = request(root/rev, work, compiler, refs[rev], cache)
                require(cache.tick == (i+1)*len(UNITS), 'unit order')
                emit('HIST_BUILD', [block, arm, i, elapsed, cache.released, samples])


if __name__ == '__main__':
    run(Path(sys.argv[1]).resolve())
