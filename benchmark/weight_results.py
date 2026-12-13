"""Offline paired analysis. Resample complete blocks within a single host only."""
import json
import math
from pathlib import Path
import random
import statistics as st
import sys

from benchmark.weights import (ARMS, REV, BURSTS, WIDTH, INTERVAL, decide,
                               features, require, schedule)


def paired(values, samples, statistic=st.mean):
    differences = sorted(statistic([values[i] for i in indices]) for indices in samples)
    return [round(v, 4) for v in [statistic(values), differences[249], differences[9749]]]


def p99(row):
    rank = math.ceil(.99 * row['requests'])
    return row['tail'][rank - row['requests'] - 1]


def partition(bundle):
    require(bundle['meta']['revision'] == REV, 'wrong workload')
    expected = [(i, first, swap, a) for i, first, swap, arms in schedule() for a in arms]
    rows = bundle['rows']
    require([(r['index'], r['first'], r['swap'], r['arm']) for r in rows] == expected,
            'missing or reordered trial')
    blocks = [{} for _ in range(12)]
    for row in rows:
        check(row)
        if row['index'] >= 0:
            blocks[row['index']][row['arm']] = row
    return rows[:4], blocks


def check(row):
    require(row['requests'] == WIDTH * BURSTS and len(row['tail']) == 16
            and sorted(row['tail']) == row['tail'] and row['tail'][0] > 0, 'invalid tail')
    trace = row['trace']
    events = [i for i, pt in enumerate(trace) if pt[6] is not None]
    require(events == row['events'] and [trace[i][6] for i in events] ==
            [row['first'], not row['first']], 'missing wait event')
    require(events[0] > 0 and events[0]+2 < events[1] and events[1]+2 < len(trace),
            'incomplete observation window')
    require(row['wall'] > trace[-1][0] and row['offset'] < trace[events[0]][0],
            'invalid interval')
    require(all(a[0] < b[0] and a[1] <= b[1] for a, b in zip(trace, trace[1:])),
            'nonmonotonic observations')
    for i, point in enumerate(trace):
        require(point[5] in (50, 100, 200), 'invalid weight')
        # The live expiry uses a clock read just before measuring an event.
        # For intervening ticks near the expiry boundary, the log alone
        # cannot determine whether the hint had already expired.
        if row['arm'] in ('default', 'static', 'os') or point[6] is not None:
            prev = min(trace[:i], key=lambda x: abs(point[0]-x[0]-100_000)) if i else point
            flag = point[6]
            if flag is not None and row['arm'] == 'shuffled' and row['swap']:
                flag = not flag
            require(point[5] == decide(row['arm'], features(prev, point), flag),
                    'weight decision mismatch')


def observations(blocks):
    result = []
    for i, block in enumerate(blocks):
        row = block['default']
        trace = row['trace']
        for event in row['events']:
            now = trace[event]
            prev = min(trace[:event], key=lambda x: abs(now[0]-x[0]-100_000))
            later = trace[event+2]
            local = now[6]
            result.append(dict(block=i, x=features(prev, now), hints=int(local),
                               shuffled=int(local != row['swap']),
                               y=100 * features(now, later)[0], width=later[0]-now[0]))
    return result


def predict(dataset, target, arm):
    def inputs(point):
        return point['x'] + ([] if arm == 'os' else [point[arm]])
    train = [x for x in dataset if x['block'] != target['block']]
    order = sorted(train, key=lambda x: math.dist(inputs(x), inputs(target)))
    return st.median(x['y'] for x in order[:3])


def forecast(blocks, samples):
    data = observations(blocks)
    widths = [x['width'] for x in data]
    results = dict(windows=len(data), min_us=min(widths), max_us=max(widths),
                   outside=sum(not 90000 <= w <= 110000 for w in widths))
    loss = {}
    for arm in ('os', 'hints', 'shuffled'):
        errors = [abs(predict(data, t, arm)-t['y']) for t in data]
        loss[arm] = [st.mean(errors[i:i+2]) for i in range(0, len(errors), 2)]
        results[arm+'_mae_ms'] = round(st.mean(errors), 4)
    for name in ('os', 'shuffled'):
        results['hints_minus_'+name] = paired([a-b for a, b in zip(loss['hints'], loss[name])], samples)
    return results


def onset_diagnostics(blocks, samples):
    """Post hoc. Compare the local build onset, matched within each block."""
    cpu_delta = {1: [], 2: []}
    weights = {}
    for block in blocks:
        windows = {}
        for arm in ('os', 'hints'):
            row = block[arm]
            start = row['events'][0 if row['first'] else 1]
            windows[arm] = row['trace'][start:start+3]
        for step in cpu_delta:
            def used(window):
                return 50 * step * features(window[0], window[step])[0]
            cpu_delta[step].append(used(windows['hints']) - used(windows['os']))
        for arm, window in windows.items():
            key = arm + '_' + '_'.join(str(p[5]) for p in window)
            weights[key] = weights.get(key, 0) + 1
    return dict(weight_sequences=weights,
                hints_minus_os_cpu_ms={str(k*50): paired(v, samples, st.median)
                                       for k, v in cpu_delta.items()})


def summarize(bundle):
    warm, blocks = partition(bundle)
    deadline = st.median(r['wall'] for r in warm)
    limit = st.median(p99(r) for r in warm) * 1.1
    rng = random.Random(706)
    samples = [rng.choices(range(len(blocks)), k=len(blocks)) for _ in range(10000)]
    measurements, arms, deltas = {}, {}, {}
    for arm in ARMS:
        rows = [b[arm] for b in blocks]
        ontime = [int(r['wall'] <= deadline) for r in rows]
        protected = [int(p99(r) <= limit) for r in rows]
        joint = [a*b for a,b in zip(ontime, protected)]
        times = [r['wall']/1000 for r in rows]
        latency = [p99(r)/1000 for r in rows]
        measurements[arm] = dict(ontime_pp=[100*x for x in ontime], joint_pp=[100*x for x in joint],
                                 wall_ms=times, p99_ms=latency)
        arms[arm] = dict(ontime=sum(ontime), protected=sum(protected), joint=sum(joint),
                         wall_ms=round(st.median(times), 4), p99_ms=round(st.median(latency), 4),
                         beyond_load=sum(r['wall'] > r['offset'] + BURSTS*INTERVAL for r in rows),
                         worst_slip_us=max(r['worst_slip'] for r in rows),
                         weights=sorted({x[5] for r in rows for x in r['trace']}))
    for arm in ARMS:
        if arm != 'hints':
            deltas[arm] = {k: paired([a-b for a,b in zip(v, measurements[arm][k])], samples,
                                     st.mean if k.endswith('_pp') else st.median)
                           for k, v in measurements['hints'].items()}
    passed = all(deltas[a]['ontime_pp'][1] > 0 and arms['hints']['protected'] >= arms[a]['protected']
                 for a in ('os', 'shuffled'))
    return dict(arch=bundle['meta']['arch'], deadline_ms=deadline/1000,
                limit_ms=round(limit/1000, 5), prediction=forecast(blocks, samples),
                arms=arms, hints_minus=deltas, control_gate=passed,
                posthoc_onset=onset_diagnostics(blocks, samples))


if __name__ == '__main__':
    for filename in sys.argv[1:]:
        print(json.dumps(summarize(json.loads(Path(filename).read_text())), indent=2))
