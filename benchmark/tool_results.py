"""Check trusted fixture results and compare within the same native returns."""
from collections import Counter, defaultdict
import json
import random
import re
from statistics import fmean, median

from benchmark.agent_replay import (ARMS, MODELS, ROOT, SEED, STATES, require, schedule)

PAIRS = (('pause_cache', 'ready_build'), ('ready_cache', 'ready_build'),
         ('pause_cache', 'pause_build'), ('pause_build', 'ready_build'),
         ('pause_cache', 'ready_cache'))


def load_run(arch):
    parts = [json.loads((ROOT/f'tool-cli-1-{arch}-{i}.json').read_text()) for i in range(1, 5)]
    require(all(p['meta'] == parts[0]['meta'] and p['meta']['arch'] == arch and
                len(p['rows']) == 176 for p in parts), 'incomplete or mixed archive')
    return parts[0]['meta'], [r for p in parts for r in p['rows']]


def validate(meta, rows):
    plan = list(schedule())
    keys = {k for *_, seq in plan for k in seq}
    ref = meta['reference']
    require(len(ref) == len(keys) and {(a,b) for a,b,d in ref} == keys and
            len({d for a,b,d in ref}) == len(ref) and
            all(re.fullmatch('[0-9a-f]{64}', d) for a,b,d in ref), 'invalid reference')
    require(len(rows) == len(plan), 'missing trials')
    groups = defaultdict(lambda: defaultdict(dict))
    for idx, ((i, values), (model, task, state, arm, seq)) in enumerate(zip(rows, plan)):
        require(idx == i and len(seq) == len(values), 'wrong trial order or length')
        for j, sample in enumerate(values):
            require(len(sample) == 4 and all(type(x) is int and x >= 0 for x in sample),
                    'invalid timing')
            pause, resume, work, hit = sample
            frozen = j > 0 and arm.startswith('pause')
            require(work > 0 and ((pause > 0 and resume > 0) if frozen else pause == resume == 0),
                    'unexpected freeze or missing cost')
            require(hit == int(j > 0 and arm.endswith('cache') and seq[j-1] == seq[j]),
                    'invalid hit')
            groups[state][model, task, j][arm] = sample
    return groups


def latency(sample):
    return (sample[1]+sample[2])/1000


def compare(group, left, right, projects, draws):
    diffs = defaultdict(list)
    models = defaultdict(list)
    base, values = [], []
    for (model, task, _), pair in group.items():
        baseline = latency(pair[right])
        diff = latency(pair[left])-baseline
        diffs[task.rsplit('-', 1)[0]].append(diff)
        models[model].append(diff)
        values.append(diff)
        base.append(baseline)
    sums = [sum(diffs[p]) for p in projects]
    counts = [len(diffs[p]) for p in projects]
    samples = sorted(sum(sums[i] for i in row)/sum(counts[i] for i in row) for row in draws)
    loo = [(sum(sums)-v)/(sum(counts)-c) for v,c in zip(sums, counts)]
    rd = lambda x: round(x, 6)
    return dict(delta=[rd(x) for x in (fmean(values), samples[249], samples[9749])],
                saved_pct=rd(-100*fmean(values)/fmean(base)),
                equal_project=rd(fmean(fmean(v) for v in diffs.values())),
                omit_one=[rd(min(loo)), rd(max(loo))],
                cohorts={m: rd(fmean(models[m])) for m in MODELS})


def report(meta, rows):
    groups = validate(meta, rows)
    result = {}
    for state in STATES:
        full = groups[state]
        group = {k:v for k,v in full.items() if k[2] > 0}
        projects = sorted({task.rsplit('-', 1)[0] for _,task,_ in group})
        rng = random.Random(SEED)
        draws = [rng.choices(range(len(projects)), k=len(projects)) for _ in range(10000)]
        means = {}
        for arm in ARMS:
            data = [v[arm] for v in group.values()]
            require(len(group) == 195 and len(full) == 283, 'changed scope')
            means[arm] = dict(returns=len(data), hits=sum(v[3] for v in data),
                pause=round(fmean(v[0] for v in data)/1000, 6),
                resume=round(fmean(v[1] for v in data)/1000, 6),
                tool=round(fmean(v[2] for v in data)/1000, 6),
                response=round(fmean(map(latency, data)), 6),
                median=round(median(map(latency, data)), 6),
                with_pause=round(fmean(sum(v[:3]) for v in data)/1000, 6),
                including_first=round(fmean(latency(v[arm]) for v in full.values()), 6))
        pairs = {a+'-'+b:compare(group, a, b, projects, draws) for a,b in PAIRS}
        result[state] = dict(means=means, pairs=pairs, projects=dict(Counter(
            task.rsplit('-', 1)[0] for _,task,_ in group)))
    primary = result['edited']['pairs']['pause_cache-ready_build']
    result['passes'] = primary['saved_pct'] >= 10 and primary['delta'][2] < 0
    return result


if __name__ == '__main__':
    for arch in ('x86_64','aarch64'):
        print(arch, json.dumps(report(*load_run(arch)), indent=2))
