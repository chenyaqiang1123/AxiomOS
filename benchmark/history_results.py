"""Offline verification of the fixed-history experiment. No Git or GCC needed."""
from collections import Counter
import json
from pathlib import Path
import re
from statistics import fmean

from benchmark.build_history import ARMS, N, PIN, UNITS, WARM, require, schedule

ROOT = Path(__file__).parent


def load(arch):
    base = f'history-{arch}-'
    refs = json.loads((ROOT/(base+'refs.json')).read_text())
    require(refs['meta']['arch'] == arch, 'architecture mismatch')
    rows = []
    for block in range(4):
        part = json.loads((ROOT/(base+str(block)+'.json')).read_text())
        require(len(part) == N*len(ARMS) and all(r[0] == block for r in part), 'mixed blocks')
        rows.extend(part)
    return refs, rows


def at(seq, index):
    require(type(index) is int and 0 <= index < len(seq), 'invalid dictionary index')
    return seq[index]


def expand(refs):
    revs = []
    for rev, ids, library, manifest, dep in refs['history']:
        files = {p: at(refs['digests'], i) for p,i in manifest.items()}
        revs.append([rev, ids, library, files, at(refs['deps'], dep)])
    return revs


def changes(revs, objects):
    # One observation per unit per adjacent pair, irrespective of timing repeats.
    counts, fanout = Counter(), Counter()
    seen = [set() for _ in UNITS]
    for i, (_, ids, _, files, deps) in enumerate(revs):
        require(len(ids) == len(deps) == len(UNITS), 'missing units')
        require(set(files) == set().union(*deps) and
                all(re.fullmatch('[0-9a-f]{40}', h) for h in files.values()), 'bad manifest')
        affected = 0
        for j, (u, k, names) in enumerate(zip(UNITS, ids, deps)):
            src = u+'.c'
            require(src in names and names == sorted(set(names)), 'bad dependencies')
            digest = at(objects, k)[3]
            if i:
                _, old_ids, _, before, prior = revs[i-1]
                prev = old_ids[j]
                source_changed = before[src] != files[src]
                changed = {p for p in set(names)|set(prior[j])
                           if before.get(p) != files.get(p) or (p in names) != (p in prior[j])}
                key_change = k != prev
                binary_change = digest != objects[prev][3]
                counts.update(transitions=1, source=source_changed,
                              dependency_only=bool(changed) and not source_changed,
                              input=bool(changed), key=key_change, binary=binary_change,
                              key_without_source=key_change and not source_changed,
                              changed_key_same_output=key_change and not binary_change,
                              return_to_older_key=key_change and k in seen[j])
                affected += int(key_change)
            seen[j].add(k)
        if i:
            fanout[str(affected)] += 1
    require(sum(map(len, seen)) == len(set.union(*seen)) == len(objects), 'mixed or unused keys')
    return dict(counts=counts, keys_changed_per_commit=fanout)


def replay(refs, rows):
    revs, objects = expand(refs), refs['objects']
    require(len(revs) == len({r[0] for r in revs}) == N and revs[-1][0] == PIN and
            all(re.fullmatch('[a-f0-9]{40}', r[0]) and re.fullmatch('[a-f0-9]{64}', r[2])
                for r in revs), 'unexpected history')
    for idx, (i, key, size, digest) in enumerate(objects):
        require(idx == i and type(size) is int and size > 0 and
                all(re.fullmatch('[a-f0-9]{64}', h) for h in (key, digest)), 'bad reference')
    require(len(set(o[1] for o in objects)) == len(objects), 'duplicate input key')
    audit = changes(revs, objects)
    sizes = [o[2] for o in objects]
    limit = sum(sizes[i] for i in revs[0][1])*55//100
    require(refs['meta']['budget'] == limit, 'wrong budget')
    require(len(rows) == len(ARMS)*4*N, 'incomplete run')
    results = {arm: [] for arm in ARMS}
    for trial, (block, arm) in enumerate(schedule()):
        live, counts, first, recent = set(), Counter(), {}, {}
        released = total = hits = warm_ms = warm_releases = peak = 0
        for i, (_, ids, *_) in enumerate(revs):
            b, a, step, elapsed, removed, samples = rows[trial*N+i]
            require((b,a,step) == (block,arm,i) and len(samples) == len(UNITS), 'bad schedule')
            require(type(elapsed) is int and elapsed > sum(t for t,_ in samples), 'bad elapsed')
            for j, (k, (us, used)) in enumerate(zip(ids, samples)):
                if i and arm.startswith('retire'):
                    previous = revs[i-1][1][j]
                    if previous != k and previous in live:
                        live.remove(previous)
                        released += 1
                counts[k] += 1
                recent[k] = i*len(UNITS)+j
                require(type(us) is int and us >= 0 and (us == 0) == (k in live), 'bad hit')
                if us:
                    first.setdefault(k, us)
                    # Work from a proposed copy. Rejecting a new object loses no older items.
                    proposal = live | {k}

                    def rank(x):
                        weight = first[x] if arm.endswith('cost') else 1
                        return counts[x]*weight/sizes[x], recent[x]

                    for victim in sorted(proposal, key=rank):
                        if sum(sizes[x] for x in proposal) <= limit:
                            break
                        proposal.remove(victim)
                    if k in proposal:
                        live = proposal
                elif i >= WARM:
                    hits += 1
                require(type(used) is int and used == sum(sizes[x] for x in live) <= limit,
                        'wrong occupancy')
                peak = max(peak, used)
            require(removed == released, 'wrong retirement count')
            total += elapsed
            if i == WARM-1:
                warm_ms = total/1000
                warm_releases = released
        results[arm].append(dict(ms=round(total/1000-warm_ms, 3), full_ms=total/1000,
                                 hits=hits, retired=released-warm_releases, peak=peak))
    return audit, results


def compare(left, right):
    diff = [round(a['ms']-b['ms'], 3) for a,b in zip(left, right)]
    base = fmean(r['ms'] for r in right)
    loo = [fmean(diff[:i]+diff[i+1:]) for i in range(len(diff))]
    saving = -100*fmean(diff)/base
    return dict(delta_ms=diff, mean_ms=round(fmean(diff), 3), saved_pct=round(saving, 4),
                omit_one_ms=[round(min(loo), 3), round(max(loo), 3)],
                passes=saving >= 10 and max(diff) < 0)


def capacity_sweep(refs):
    """Exploratory, deterministic frequency replay. No simulated latency."""
    from benchmark.build_history import History
    sizes = [r[2] for r in refs['objects']]
    ids = [r[1] for r in refs['history']]
    full = sum(sizes[i] for i in ids[0])
    result = {}
    for percent in (35, 55, 75, 100):
        limit = full*percent//100
        counts = {}
        for arm in ('keep_freq', 'retire_freq'):
            cache = History(arm, limit)
            hits = 0
            for i, keys in enumerate(ids):
                for k in keys:
                    if cache.lookup(k) is None:
                        # Frequency scoring never reads the timing field.
                        cache.insert(k, bytes(sizes[k]), 1)
                    elif i >= WARM:
                        hits += 1
            counts[arm] = hits
        result[str(percent)] = counts
    return result


def immediate_rollback(refs):
    """Probe a single return after each measured commit without changing the real path."""
    from copy import deepcopy
    from benchmark.build_history import History
    sizes = [r[2] for r in refs['objects']]
    ids = [r[1] for r in refs['history']]
    result = {}
    for arm in ('keep_freq', 'retire_freq'):
        cache = History(arm, refs['meta']['budget'])
        total = revisits = changed_hits = 0
        for i, keys in enumerate(ids):
            for k in keys:
                if cache.lookup(k) is None:
                    cache.insert(k, bytes(sizes[k]), 1)
            if i < WARM:
                continue
            probe = deepcopy(cache)
            for old, new in zip(ids[i-1], keys):
                revisits += old != new
                if probe.lookup(old) is None:
                    probe.insert(old, bytes(sizes[old]), 1)
                else:
                    total += 1
                    changed_hits += old != new
        result[arm] = dict(hits=total, changed=revisits, changed_hits=changed_hits)
    return result


def report(refs, rows):
    audit, results = replay(refs, rows)
    means = {a: dict(ms=round(fmean(r['ms'] for r in runs), 3),
                     full_ms=round(fmean(r['full_ms'] for r in runs), 3),
                     hits=sum(r['hits'] for r in runs), retired=sum(r['retired'] for r in runs),
                     peak=max(r['peak'] for r in runs)) for a, runs in results.items()}
    pairs = {a+'-'+b: compare(results[a], results[b])
             for a,b in [('retire_freq', 'keep_freq'), ('retire_cost', 'keep_cost'),
                         ('keep_cost', 'keep_freq'), ('retire_cost', 'retire_freq')]}
    sweep = capacity_sweep(refs)
    for a, hits in sweep['55'].items():
        require(all(b['hits'] == hits for b in results[a]), 'frequency replay drift')
    return dict(audit=audit, means=means, comparisons=pairs, blocks=results,
                exploratory_hits=sweep, simulated_returns=immediate_rollback(refs),
                passes=pairs['retire_freq-keep_freq']['passes'])


if __name__ == '__main__':
    for arch in ('x86_64', 'aarch64'):
        print(arch, json.dumps(report(*load(arch)), indent=2))
