"""Replay only published anonymized Mooncake IDs. No text or model required."""
from collections import OrderedDict, deque
from hashlib import sha1
import json
from pathlib import Path
import sys

PIN = '47e9b5b5934ac6a7e6e98d886699d1b287ddbcec'
FILES = {
    'conversation': ('5a371794b81d7fc7487ec8a02a2c631bcc7fbdf8', 3029533, 12031),
    'synthetic': ('e4838049c0dcfc358a5f24ab08251279475cba94', 1136313, 3993),
    'toolagent': ('b765599d1e0828b37f68d481563c385d3c11de54', 4415857, 23608),
}
BLOCK = 512
CAPS = (1024, 4096, 16384)
DELAYS = (0, 1000, 10000)


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def encode(lines):
    # An ID is scoped to its parent. Intern paths instead of storing duplicate tuples.
    trie, parents, requests = {}, {}, []
    short = partial = moved = 0
    for i, line in enumerate(lines):
        row = json.loads(line)
        ts, length, ids = (row[k] for k in ('timestamp', 'input_length', 'hash_ids'))
        check(type(ts) in (float, int) and ts >= 0 and type(length) is int and length >= 0
              and isinstance(ids, list) and all(type(k) is int for k in ids), 'invalid trace')
        short += len(ids) < length//BLOCK
        partial += len(ids) > length//BLOCK
        chain = []
        parent = 0
        for k in ids[:length//BLOCK]:
            parents.setdefault(k, set()).add(parent)
            parent = trie.setdefault((parent, k), len(trie)+1)
            chain.append(parent)
        requests.append((ts, i, chain, length))
    requests.sort()
    moved = sum(idx != i for i, (_,idx,_,_) in enumerate(requests))
    return requests, dict(requests=len(requests), tokens=sum(r[3] for r in requests),
        blocks=sum(len(r[2]) for r in requests), paths=len(trie), reordered=moved,
        fewer_ids=short, extra_ids=partial, multiple_parents=sum(len(p)>1 for p in parents.values()))


def simulate(requests, cap, delay, reverse):
    cache, published, pending = OrderedDict(), set(), deque()
    hits = contiguous = upper = broken = 0
    for ts, _, chain, _ in requests:
        while pending and pending[0][0] <= ts and pending[0][1] < ts:
            _, _, previous = pending.popleft()
            published.update(previous)
            for k in reversed(previous) if reverse else previous:
                cache[k] = None
                cache.move_to_end(k)
                if len(cache) > cap:
                    cache.popitem(last=False)
        ok = True
        gap = False
        for k in chain:
            upper += k in published
            found = k in cache
            hits += found
            ok = ok and found
            contiguous += ok
            gap |= found and not ok
        broken += gap
        pending.append((ts+delay, ts, chain))
    check(0 <= contiguous <= hits <= upper and len(cache) <= cap, 'impossible totals')
    return [hits, contiguous, upper, broken]


def read_trace(folder, name):
    oid, size, count = FILES[name]
    raw = (folder/(name+'_trace.jsonl')).read_bytes()
    check(len(raw) == size and sha1(b'blob '+str(size).encode()+b'\0'+raw).hexdigest() == oid,
          'upstream file drift')
    lines = raw.splitlines()
    check(len(lines) == count, 'request count drift')
    return lines


def collect(folder, name):
    oid, _, count = FILES[name]
    requests, info = encode(read_trace(folder, name))
    check(info['requests'] == count and info['tokens'] > 0, 'request count drift')
    rows = [[cap, delay, rev, *simulate(requests, cap, delay, rev)]
            for cap in CAPS for delay in DELAYS for rev in (False, True)]
    return dict(name=name, pin=PIN, oid=oid, info=info, rows=rows)


if __name__ == '__main__':
    for trace in FILES:
        print('PREFIX_TRACE', json.dumps(collect(Path(sys.argv[1]), trace), separators=(',', ':')),
              flush=True)
