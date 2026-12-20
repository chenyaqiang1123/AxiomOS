"""Replay recorded decisions and summarize paired native build trials offline."""
import json
from pathlib import Path
import random
from statistics import mean, median
import sys

from benchmark.build_state import ARMS, BLOCKS, SEED, TRACES, Store, require, schedule
from benchmark.weight_results import paired


def followup_schedule():
    rng = random.Random(709)
    for b in range(12):
        for name in rng.sample(list(TRACES), len(TRACES)):
            for hold in rng.sample([False, True], 2):
                yield b, name, hold


def validate(bundle, followup=False):
    meta, rows = bundle['meta'], bundle['rows']
    refs = meta['refs']
    require(set(refs) == set('ABCD') and len({v['sha'] for v in refs.values()}) == 4,
            'missing or indistinguishable objects')
    for ref in refs.values():
        require(len(ref['costs']) == 3 and min(ref['costs']) > 0
                and 0 < ref['size'] <= 1024*1024, 'invalid calibration')
    sizes = sorted(v['size'] for v in refs.values())
    require(meta['budget'] == sum(sizes[-2:]) < sum(sizes[:3]), 'invalid budget')
    field = 'hold' if followup else 'arm'
    expected_order = list(followup_schedule() if followup else schedule())
    require([(r['block'], r['trace'], r[field]) for r in rows] == expected_order,
            'incomplete or reordered run')
    # Replay the four variant identities with dummy payloads of the original lengths.
    # Native object equality was checked during collection only.
    payload = {k: bytes(v['size']) for k, v in refs.items()}
    for row in rows:
        seq = TRACES[row['trace']]
        require(len(row['steps']) == len(seq), 'incomplete sequence')
        arm = 'lru' if followup else row['arm']
        cache = Store(arm, meta['budget'])
        for i, (k, (action, obj, total, used)) in enumerate(zip(seq, row['steps'])):
            require(0 < obj < total, 'invalid duration')
            expected = 'D'
            if arm != 'direct':
                if cache.lookup(k, median(refs[k]['costs'])) is not None:
                    expected = 'H'
                elif followup and row['hold'] and i in (6, 7):
                    expected = 'B'
                else:
                    expected = 'M' if cache.offer(k, payload[k]) else 'B'
            require(action == expected and used == cache.used, 'inconsistent action or size')
        require(row['peak'] == cache.peak, 'wrong peak')


def hold_results(bundle):
    validate(bundle, followup=True)
    rng = random.Random(709)
    samples = [rng.choices(range(12), k=12) for _ in range(10000)]
    result, diffs = {}, {}
    for name in TRACES:
        times = {}
        for hold in (False, True):
            times[hold] = [sum(s[2] for s in r['steps'][6:])/1000 for r in bundle['rows']
                           if r['trace'] == name and r['hold'] == hold]
        d = [a-b for a, b in zip(times[True], times[False])]
        diffs[name] = d
        result[name] = dict(lru_ms=median(times[False]), hold_ms=median(times[True]),
                            delta_ms=paired(d, samples, median), mean_delta_ms=mean(d))
    result['direction'] = result['return']['delta_ms'][2] < 0 < result['stay']['delta_ms'][1]
    mix = [(a+b)/2 for a, b in zip(diffs['stay'], diffs['return'])]
    result['balanced_mean_ms'] = paired(mix, samples, mean)
    cost, saving = mean(diffs['stay']), -mean(diffs['return'])
    result['break_even'] = cost/(cost+saving) if cost > 0 and saving > 0 else None
    # Post hoc sensitivity of the ratio. Preserve the paired block draw.
    thresholds = []
    for indices in samples:
        c = mean(diffs['stay'][i] for i in indices)
        s = -mean(diffs['return'][i] for i in indices)
        if c > 0 and s > 0:
            thresholds.append(c / (c+s))
    thresholds.sort()
    result['posthoc_break_even_interval'] = (
        [thresholds[249], thresholds[9749]] if len(thresholds) == len(samples) else None)
    return result


def summarize(bundle):
    validate(bundle)
    rng = random.Random(SEED)
    samples = [rng.choices(range(BLOCKS), k=BLOCKS) for _ in range(10000)]
    result = {}
    for name in TRACES:
        times, summaries = {}, {}
        for arm in ARMS:
            steps = [r['steps'] for r in bundle['rows'] if r['trace'] == name and r['arm'] == arm]
            times[arm] = [sum(s[2] for s in row[6:])/1000 for row in steps]
            actions = [''.join(s[0] for s in row) for row in steps]
            require(len(set(actions)) == 1, 'non-reproducible actions')
            summaries[arm] = dict(actions=actions[0], hits=actions[0].count('H'),
                                  bypass=actions[0].count('B'),
                                  total_ms=median(sum(s[2] for s in row) for row in steps)/1000,
                                  post_ms=median(times[arm]))
        for arm in ARMS:
            def difference(other):
                return paired([a-b for a, b in zip(times[arm], times[other])], samples, median)
            summaries[arm]['vs_direct_ms'] = difference('direct')
            if arm == 'value':
                summaries[arm]['vs_controls_ms'] = {k: difference(k) for k in ('lru', 'gated', 'aged')}
        result[name] = summaries
    result['advance'] = all(result[name]['value']['vs_controls_ms'][k][2] < 0
                            for name in TRACES for k in ('lru', 'gated'))
    return result


if __name__ == '__main__':
    for path in sys.argv[1:]:
        bundle = json.loads(Path(path).read_text())
        analyze = hold_results if 'hold' in bundle['rows'][0] else summarize
        print(bundle['meta']['arch'], json.dumps(analyze(bundle), indent=2))
