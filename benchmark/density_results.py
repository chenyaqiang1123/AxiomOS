"""Reconstruct all cache decisions from the timing records without object files."""
from collections import Counter
from itertools import combinations
import json
from pathlib import Path
import random
import re
from statistics import fmean

from benchmark.build_density import ARMS, FOLLOW, REVS, SEED, TRACE, UNITS, require, schedule

ROOT = Path(__file__).parent


def load(arch, follow=False):
    data = json.loads((ROOT/f'density-{2 if follow else 1}-{arch}.json').read_text())
    require(data['meta']['arch'] == arch, 'mixed architecture')
    return data


def optimal(live, sizes, counts, first, recent, cap, weighted):
    ordered = sorted(live, key=recent.get, reverse=True)

    def value(keys):
        return (sum(counts[k]*(first[k] if weighted else 1) for k in keys),
                tuple(k in keys for k in ordered))

    feasible = (items for n in range(len(ordered)+1)
                for items in combinations(ordered, n)
                if sum(sizes[k][0] for k in items) <= cap)
    return set(max(feasible, key=value))


def validate(data, follow=False):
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
    require([tuple(r[:2]) for r in rows] == list(schedule(follow)), 'incomplete or reordered blocks')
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
                before = live.copy()
                if arm != 'direct':
                    live.add(key)

                def rank(k):
                    weight = first[k] if arm.endswith('cost') else 1
                    score = 0 if arm == 'lru' else counts[k]*weight/sizes[k][0]
                    return score, recent[k]

                if arm.startswith('subset_'):
                    live = optimal(live, sizes, counts, first, recent, cap, arm.endswith('cost'))
                else:
                    for victim in sorted(live, key=rank):
                        if sum(sizes[k][0] for k in live) <= cap:
                            break
                        live.remove(victim)
                    if arm.startswith('rollback_') and key not in live:
                        live = before
                total = sum(sizes[k][0] for k in live)
                require(used == total, 'wrong occupancy')


def comparison(cost, base, seed=SEED):
    delta = [x-y for x,y in zip(cost, base)]
    rng = random.Random(seed)
    boot = sorted(fmean(rng.choices(delta, k=len(delta))) for _ in range(10000))
    loo = [fmean(delta[:i]+delta[i+1:]) for i in range(len(delta))]
    return dict(delta_ms=[round(x, 4) for x in (fmean(delta), boot[249], boot[9749])],
                saved_pct=round(-100*fmean(delta)/fmean(base), 4),
                wins=sum(x < 0 for x in delta),
                omit_one_ms=[round(min(loo), 4), round(max(loo), 4)])


def report(data, follow=False):
    validate(data, follow)
    refs = data['meta']['refs']
    times, result = {}, {}
    for name in (FOLLOW if follow else ARMS):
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
    if follow:
        pairs = {}
        for a,b in ((3, 2), (1, 0), (3, 1), (2, 0)):
            name = FOLLOW[a]+'-'+FOLLOW[b]
            pairs[name] = comparison(times[FOLLOW[a]], times[FOLLOW[b]], SEED+1)
        primary = pairs['subset_cost-subset_freq']
    else:
        pairs = {arm: comparison(times['cost'], times[arm]) for arm in ARMS[:-1]}
        primary = pairs['freq']
    shared = [u for u, a, b in zip(UNITS, refs['A']['objects'], refs['B']['objects'])
              if a[0] == b[0]]
    if follow:
        exploratory = comparison(times['subset_cost'], times['rollback_freq'], SEED+1)
        return dict(arms=result, pairs=pairs, unchanged_keys=shared,
                    posthoc_subset_cost_minus_rollback_freq=exploratory,
                    passes=primary['saved_pct'] >= 10 and primary['delta_ms'][2] < 0)
    return dict(arms=result, cost_minus=pairs, unchanged_keys=shared,
                passes=primary['saved_pct'] >= 10 and primary['delta_ms'][2] < 0)


def replay_rollback(data):
    """Change admission only. Keep observed first-miss weights. No time estimate."""
    from benchmark.build_density import Admission
    validate(data)
    meta = data['meta']
    hits = Counter()
    for _, arm, rows in data['rows']:
        if arm not in ('freq', 'cost'):
            continue
        c = Admission('rollback_'+arm, meta['budget'])
        for version, (_, samples) in zip(TRACE, rows):
            for (key, size, _), (us, _) in zip(meta['refs'][version]['objects'], samples):
                if c.lookup(key) is None:
                    c.insert(key, bytes(size), c.first.get(key, us))
                else:
                    hits[arm] += 1
    return dict(hits)


if __name__ == '__main__':
    for arch in ('x86_64', 'aarch64'):
        print(arch, json.dumps(report(load(arch)), indent=2))
        print('Fixed weights, rollback hits', replay_rollback(load(arch)))
        print(arch, json.dumps(report(load(arch, True), True), indent=2))
