"""Replay concurrency bounds, validate the workload and compute paired contrasts."""
import json
from pathlib import Path
import random
from statistics import fmean, median

from benchmark.burst_scope import N, MIB, CAPS, require
from benchmark.restore_burst import BLOCKS, SEED, COUNT, PERIOD, POLICIES, schedule

PAIRS = [('two', 'all'), ('hot_all', 'all'), ('hot_two', 'all'), ('hot_two', 'hot_all')]
TIMES = ('last_hot', 'last_full', 'peer_p99')


def verify_dispatch(row):
    scans, order = row['scans'], row['order']
    width, barrier = POLICIES[row['arm']]
    require(len(scans) == N and sorted(order) == list(range(N)), 'wrong participants')
    for scan in scans:
        require(len(scan) == 10 and all(type(x) is int and x >= 0 for x in scan),
                'bad scan record')
        marks = [scan[i] for i in (0, 1, 2, 3, 5, 6, 7, 8)]
        require(marks == sorted(marks) and marks[0] >= row['thaw'], 'invalid timestamps')
    if barrier:
        require(max(s[3] for s in scans) <= min(s[5] for s in scans), 'barrier broken')
    for start, end in ([(0, 3), (5, 8)] if barrier else [(0, 8)]):
        sent = [scans[i][start] for i in order]
        require(sent == sorted(sent), 'wrong launch order')
        for n, t in enumerate(sent):
            completed = sum(scans[i][end] <= t for i in order[:n])
            require(n-completed < width, 'concurrency exceeded')


def measure(row):
    verify_dispatch(row)
    tail = row['tail']
    require(row['count'] == COUNT and len(tail) == 5 and tail == sorted(tail)
            and tail[0] > 0, 'incomplete peer')
    require(0 <= row['partial'] <= N and row['thaw'] >= 0, 'invalid controls')
    warm, cold, end = (row[k] for k in ('before', 'cold', 'after'))
    for snap in (warm, cold, end):
        require(len(snap) == 8 and min(snap) >= 0 and not (snap[3] or snap[5] or snap[6]),
                'memory or swap error')
    require(warm[0] >= 276*MIB and warm[1] <= 160*MIB and warm[4] <= cold[4] <= end[4]
            and warm[7] <= cold[7] <= end[7], 'bad counters')
    scans = row['scans']
    slow = max(scans, key=lambda scan: scan[3])
    last = max(s[8] for s in scans)
    return dict(last_hot=slow[3]/1000, last_full=last/1000, peer_p99=tail[-3]/1000,
                slow_sent=slow[0]/1000, slow_read=(slow[2]-slow[1])/1000,
                hot_mean=fmean(s[3] for s in scans)/1000,
                hot_major=sum(s[4] for s in scans), full_major=sum(s[9] for s in scans),
                cold_mib=cold[0]/MIB, end_mib=end[0]/MIB, partial=row['partial'],
                max_events=end[4]-cold[4], over_window=int(last > COUNT*PERIOD))


def interval(values, samples):
    draws = sorted(sum(values[i] for i in idx)/BLOCKS for idx in samples)
    return [round(v, 5) for v in (fmean(values), draws[249], draws[9749])]


def evaluate(bundle):
    rows = bundle['rows']
    keys = [(r['b'], r['cap'], r['arm'], r['order']) for r in rows]
    require(keys == list(schedule()), 'missing trial, changed order or assignment')
    rng = random.Random(SEED)
    samples = [rng.choices(range(BLOCKS), k=BLOCKS) for _ in range(10000)]
    result = {}
    for cap in CAPS:
        by_arm, summary, comparisons = {}, {}, {}
        for arm in POLICIES:
            values = [measure(r) for r in rows if r['cap'] == cap and r['arm'] == arm]
            by_arm[arm] = values
            stats = {k: round(fmean(v[k] for v in values), 5) for k in values[0]}
            stats.update(hit_cap=sum(v['max_events'] > 0 for v in values),
                         outside=sum(v['over_window'] for v in values),
                         median_hot=round(median(v['last_hot'] for v in values), 5),
                         median_full=round(median(v['last_full'] for v in values), 5))
            summary[arm] = stats
        for a, b in PAIRS:
            delta = {}
            for k in TIMES:
                vals = [x[k]-y[k] for x, y in zip(by_arm[a], by_arm[b])]
                delta[k] = interval(vals, samples)
            saved = -100*delta['last_hot'][0]/summary[b]['last_hot']
            criteria = dict(hot=saved >= 10 and delta['last_hot'][2] < 0,
                            full=delta['last_full'][2] <= .10*summary[b]['last_full'],
                            peer=delta['peer_p99'][2] <= .5)
            comparisons[a+'-'+b] = dict(delta=delta, saved_pct=round(saved, 3), checks=criteria)
        result[str(cap)] = dict(means=summary, pairs=comparisons)
    tight = result['208']
    valid = tight['means']['all']['hit_cap'] >= 10
    result['pressure'] = valid
    result['screen'] = {arm: valid and all(tight['pairs'][arm+'-all']['checks'].values())
                        for arm in ('two', 'hot_all', 'hot_two')}
    return result


def load(arch):
    base = Path(__file__).parent
    parts = [json.loads((base / f'burst-1-{arch}-{i}.json').read_text()) for i in (1, 2, 3)]
    require(all(p['meta'] == parts[0]['meta'] and p['meta']['arch'] == arch
                for p in parts), 'mixed runs')
    return dict(meta=parts[0]['meta'], rows=[r for p in parts for r in p['rows']])


if __name__ == '__main__':
    for arch in ('x86_64', 'aarch64'):
        print(arch, json.dumps(evaluate(load(arch)), indent=2))
