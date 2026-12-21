"""Reconstruct all cache decisions from the timing records without object files."""
from collections import Counter
import json
from pathlib import Path
import random
import re
from statistics import fmean

from benchmark.build_density import ARMS, REVS, SEED, TRACE, UNITS, require, schedule

ROOT = Path(__file__).parent


def load(arch):
    data = json.loads((ROOT/f'density-1-{arch}.json').read_text())
    require(data['meta']['arch'] == arch, 'mixed architecture')
    return data


def validate(data):
    meta, rows = data['meta'], data['rows']
    refs = meta['refs']
    require(meta['revs'] == REVS and refs.keys() == REVS.keys(), 'wrong versions')
    sizes = {}
    for ref in refs.values():
        require(re.fullmatch('[a-f0-9]{64}', ref['library']) and
                len(ref['objects']) == len(UNITS), 'missing references')
        for key, size, digest in ref['objects']:
            require(type(size) is int and size > 0 and
                    all(re.fullmatch('[a-f0-9]{64}', x) for x in (key, digest)) and
                    sizes.setdefault(key, (size, digest)) == (size, digest), 'invalid object')
    cap = sum(obj[1] for obj in refs['A']['objects'])*55//100
    require(cap == meta['budget'] and cap > 0, 'changed budget')
    require([tuple(r[:2]) for r in rows] == list(schedule()), 'incomplete or reordered blocks')
    for _, arm, requests in rows:
        require(len(requests) == len(TRACE), 'missing build')
        counts, first, recent, live = Counter(), {}, {}, set()
        for i, (v, (elapsed, units)) in enumerate(zip(TRACE, requests)):
            require(len(units) == len(UNITS) and type(elapsed) is int and
                    elapsed > sum(x[0] for x in units), 'bad timing')
            for j, (cost, used) in enumerate(units):
                key = refs[v]['objects'][j][0]
                require(type(cost) is int and cost >= 0 and type(used) is int and
                        (cost == 0) == (key in live), 'impossible hit')
                recent[key] = i*len(UNITS)+j
                counts[key] += 1
                first.setdefault(key, cost)
                if arm != 'direct':
                    live.add(key)

                def rank(k):
                    weight = first[k] if arm == 'cost' else 1
                    score = 0 if arm == 'lru' else counts[k]*weight/sizes[k][0]
                    return score, recent[k]

                order = sorted(live, key=rank)
                total = sum(sizes[k][0] for k in live)
                for victim in order:
                    if total <= cap:
                        break
                    live.remove(victim)
                    total -= sizes[victim][0]
                require(used == total, 'wrong occupancy')


def comparison(cost, base):
    delta = [x-y for x,y in zip(cost, base)]
    rng = random.Random(SEED)
    boot = sorted(fmean(rng.choices(delta, k=len(delta))) for _ in range(10000))
    loo = [fmean(delta[:i]+delta[i+1:]) for i in range(len(delta))]
    return dict(delta_ms=[round(x, 4) for x in (fmean(delta), boot[249], boot[9749])],
                saved_pct=round(-100*fmean(delta)/fmean(base), 4),
                wins=sum(x < 0 for x in delta),
                omit_one_ms=[round(min(loo), 4), round(max(loo), 4)])


def report(data):
    validate(data)
    refs = data['meta']['refs']
    times, result = {}, {}
    for name in ARMS:
        requests = [r for _, arm, r in data['rows'] if arm == name]
        times[name] = [sum(t for t,_ in r)/1000 for r in requests]
        totals = Counter()
        for r in requests:
            for _, units in r:
                for u, (us, _) in zip(UNITS, units):
                    totals[u] += int(us == 0)
        result[name] = dict(mean_ms=round(fmean(times[name]), 4),
            step_ms=[round(fmean(r[i][0] for r in requests)/1000, 4) for i in range(len(TRACE))],
            hits=sum(totals.values()), by_unit=dict(totals),
            peak_bytes=max(x[1] for r in requests for _,units in r for x in units))
    pairs = {arm: comparison(times['cost'], times[arm]) for arm in ARMS[:-1]}
    primary = pairs['freq']
    shared = [u for u, a, b in zip(UNITS, refs['A']['objects'], refs['B']['objects'])
              if a[0] == b[0]]
    return dict(arms=result, cost_minus=pairs, unchanged_keys=shared,
                passes=primary['saved_pct'] >= 10 and primary['delta_ms'][2] < 0)


if __name__ == '__main__':
    for arch in ('x86_64', 'aarch64'):
        print(arch, json.dumps(report(load(arch)), indent=2))
