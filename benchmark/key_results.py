"""Independently reconstruct the paired study from the published records."""
from collections import Counter
import json
from pathlib import Path
import re
from statistics import fmean

from benchmark.key_audit import ARMS, ENDS, N, UNITS, WARM, require, schedule

ROOT = Path(__file__).parent
STARTS = {'earlier': '6755f1875e6bdbf6005a020583fe89e72fbc126b',
          'recent': '273bd189aea5e726aa6c427857c86bc3c850ea9b'}


def load(window, arch):
    data = json.loads((ROOT/f'key-{window}-{arch}.json').read_text())
    require(data['meta']['window'] == window and data['meta']['arch'] == arch, 'wrong archive')
    return data


def valid(h):
    return bool(re.fullmatch('[0-9a-f]{64}', h))


def audit(data):
    meta, objects, revs = data['meta'], data['objects'], data['revs']
    window = meta['window']
    require(len(meta['probes']) == 2, 'missing control')
    for i, pair in enumerate(meta['probes']):
        require(len(pair) == 2 and all(len(row) == 4 and all(map(valid, row)) for row in pair)
                and [a == b for a,b in zip(*pair)] == [False, True, not i, not i], 'bad control')
    require(len(revs) == len(set(r[0] for r in revs)) == N and revs[0][0] == STARTS[window]
            and revs[-1][0] == ENDS[window], 'incomplete history')
    seen, slots = {}, {}
    for i, (idx, strict, alt, size, sha) in enumerate(objects):
        require(idx == i and type(size) is int and size > 0 and
                all(map(valid, [strict, alt, sha])), 'bad object')
        for key in (strict, alt):
            require(seen.setdefault(key, (size, sha)) == (size, sha), 'conflicting outputs')
    require(len({r[1] for r in objects}) == len(objects), 'duplicate strict key')
    counts = Counter()
    for i, (rev, ids, lib) in enumerate(revs):
        require(re.fullmatch('[0-9a-f]{40}', rev) and valid(lib) and len(ids) == len(UNITS),
                'bad revision')
        for j, k in enumerate(ids):
            require(type(k) is int and 0 <= k < len(objects), 'bad id')
            _, strict, alt, _, sha = objects[k]
            for h in (strict, alt):
                require(slots.setdefault(h, j) == j, 'cross-unit key')
            if i:
                _, last, prev, _, old_sha = objects[revs[i-1][1][j]]
                change = strict != last
                counts.update(transitions=1, changes=change, identical=change and sha == old_sha,
                              recognized=change and alt == prev,
                              wrong=change and alt == prev and old_sha != sha,
                              recognized_scored=i >= WARM and change and alt == prev)
    require(set(slots) == set(seen), 'unused key')
    cap = sum(objects[k][3] for k in revs[0][1])*55//100
    require(cap == meta['budget'] and cap > 0, 'wrong budget')
    return counts, {h: v[0] for h,v in seen.items()}


def replay(data):
    counts, sizes = audit(data)
    rows, objs, revs = data['rows'], data['objects'], data['revs']
    limit = data['meta']['budget']
    require(len(rows) == 8*N, 'missing build')
    results = {a: [] for a in ARMS}
    for trial, (block, arm) in enumerate(schedule()):
        field = 1 if arm == 'strict' else 2
        live, freq, last = set(), Counter(), {}
        total = warm = hits = recovered = all_recovered = 0
        for i, (_, ids, _) in enumerate(revs):
            b, name, step, duration, samples = rows[trial*N+i]
            require((b, name, step) == (block, arm, i) and len(samples) == len(UNITS),
                    'bad schedule')
            require(type(duration) is int and duration > sum(s[0] for s in samples), 'bad time')
            total += duration
            if i < WARM:
                warm += duration
            for j, (k, (us, used)) in enumerate(zip(ids, samples)):
                key = objs[k][field]
                old = revs[i-1][1][j] if i else k
                previous = objs[old][field]
                if key != previous:
                    live.discard(previous)
                require(type(us) is int and us >= 0 and (us == 0) == (key in live), 'bad hit')
                freq[key] += 1
                last[key] = i*len(UNITS)+j
                if us == 0:
                    hits += i >= WARM
                    all_recovered += old != k
                    recovered += i >= WARM and old != k
                else:
                    plan = live | {key}
                    order = sorted(plan, key=lambda x: (freq[x]/sizes[x], last[x]))
                    for x in order:
                        if sum(sizes[h] for h in plan) <= limit:
                            break
                        plan.remove(x)
                    if key in plan:
                        live = plan
                require(type(used) is int and used == sum(sizes[x] for x in live) <= limit,
                        'bad occupancy')
        results[arm].append(dict(ms=(total-warm)/1000, full_ms=total/1000, hits=hits,
                                 recovered=recovered, all_recovered=all_recovered))
    return counts, results


def report(data):
    audit_counts, results = replay(data)
    means = {}
    for arm, trials in results.items():
        means[arm] = {field: round(fmean(r[field] for r in trials), 4) for field in trials[0]}
    delta = [round(b['ms']-a['ms'], 3) for a,b in zip(results['strict'], results['candidate'])]
    omitted = [fmean(delta[:i]+delta[i+1:]) for i in range(len(delta))]
    pct = -100*fmean(delta)/means['strict']['ms']
    return dict(audit=audit_counts, means=means, blocks=results, delta_ms=delta,
                omit_one_ms=[round(min(omitted), 4), round(max(omitted), 4)],
                saved_pct=round(pct, 4), passes=pct >= 5 and max(delta) < 0 and
                not audit_counts['wrong'])


if __name__ == '__main__':
    for window in ENDS:
        for arch in ('x86_64', 'aarch64'):
            print(window, arch, json.dumps(report(load(window, arch)), indent=2))
