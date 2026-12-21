"""Reconstruct admission decisions and replay the predeclared paired comparisons."""
import json
from pathlib import Path
import random
from statistics import fmean

from benchmark.query_admission import (ARMS, BLOCKS, CAPS, MIB, N, ROWS, SEED, admit,
                                       expected, require, schedule, series, balanced,
                                       GROUPS, REPEAT_SEED)

PAIRS = [('reserve', 'free'), ('reserve', 'eager'), ('reserve', 'barrier'),
         ('free', 'eager'), ('barrier', 'eager')]
TIMES = ('first', 'full', 'peer')


def replay(row):
    scans = row['scans']
    require(len(scans) == N and row['thaw'] >= 0, 'bad group')
    warm, cold, end = [row[k] for k in ('warm', 'cold', 'end')]
    for snap in (warm, cold, end):
        require(len(snap) == 8 and min(snap) >= 0 and not (snap[3] or snap[5] or snap[6]),
                'swap or OOM')
    require(warm[0] >= 276*MIB and warm[1] <= 160*MIB and 0 <= row['partial'] <= N
            and warm[4] <= cold[4] <= end[4], 'invalid counters')
    for s in scans:
        require(len(s) == 8 and s == sorted(s) and s[0] >= row['thaw'], 'bad clock')
    sent = [scans[i][0] for i in row['order']]
    require(sent == sorted(sent) and sent[-1] <= min(s[3] for s in scans), 'wrong order')
    pending, active, backlog = set(range(N)), set(), []
    decisions = row['decisions']
    index, previous, events, early = 0, sent[-1], cold[4], 0
    first_events = None
    # Controller delivery timestamps define the order. Initial commands precede all replies.
    for t, phase, i in sorted((s[k], k, i) for i, s in enumerate(scans) for k in (3, 7)):
        require(t >= previous, 'delivery before dispatch')
        previous = t
        if phase == 3:
            pending.remove(i)
            backlog.append(i)
        else:
            require(i in active, 'full result before admission')
            active.remove(i)
        if not backlog:
            continue
        require(index < len(decisions), 'missing decision')
        who, current, counter, released = decisions[index]
        index += 1
        require(who == i and current > 0 and events <= counter <= end[4], 'bad snapshot')
        events = counter
        if not pending and first_events is None:
            first_events = events - cold[4]
        remaining = [row['sizes'][j] for j in pending]
        before = len(backlog)
        while backlog and admit(row['arm'], row['cap'], current, remaining, len(active)):
            j = backlog.pop(0)
            require(scans[j][4] >= previous, 'early full command')
            previous = scans[j][4]
            active.add(j)
            early += int(bool(pending))
        require(before-len(backlog) == released, 'wrong release count')
    require(index == len(decisions) and not (pending or active or backlog), 'incomplete')
    first, full = (max(s[k] for s in scans) for k in (3, 7))
    count, tail = row['count'], row['tail']
    require(count == max(250, (full+1999)//2000) and len(tail) == count//100 + 1
            and sorted(tail) == tail and tail[0] > 0, 'incomplete service window')
    return dict(first=first/1000, full=full/1000, peer=tail[0]/1000, early=early,
                first_cap=int(first_events > 0), hit=int(end[4] > cold[4]),
                extended=int(full > 500000), calls=count, cold=cold[0]/MIB,
                end=end[0]/MIB, decisions=index)


def interval(values, draws):
    samples = sorted(fmean(values[i] for i in idx) for idx in draws)
    return [round(x, 5) for x in (fmean(values), samples[249], samples[9749])]


def evaluate(bundle, repeat=False):
    rows = bundle['rows']
    keys = [(r['b'], r['cap'], r['arm'], r['order'], r['sizes']) for r in rows]
    require(keys == list(balanced() if repeat else schedule()), 'changed assignment or missing wave')
    answers = {str(n): list(v) for n, v in expected(series()).items()}
    require(bundle['meta']['answers'] == answers, 'changed answers')
    rng = random.Random(REPEAT_SEED if repeat else SEED)
    blocks = GROUPS if repeat else BLOCKS
    draws = [rng.choices(range(blocks), k=blocks) for _ in range(10000)]
    if repeat:
        rows = [dict(r, arm='initial') if i % 5 == 0 else r for i, r in enumerate(rows)]
    arms = (*ARMS, 'initial') if repeat else ARMS
    contrasts = PAIRS + [('initial', 'eager')] if repeat else PAIRS
    report = {}
    for cap in ((208,) if repeat else CAPS):
        measures, stats, pairs = {}, {}, {}
        for arm in arms:
            group = [replay(dict(r, arm='eager') if arm == 'initial' else r)
                     for r in rows if r['arm'] == arm and r['cap'] == cap]
            measures[arm] = group
            stats[arm] = {key: (sum(v[key] for v in group)
                                if key in ('calls', 'hit', 'first_cap', 'extended')
                                else round(fmean(v[key] for v in group), 5)) for key in group[0]}
        for a, b in contrasts:
            delta = {k: interval([i[k]-j[k] for i, j in zip(measures[a], measures[b])], draws)
                     for k in TIMES}
            saved = -100*delta['first'][0]/stats[b]['first']
            checks = dict(first=saved >= 10 and delta['first'][2] < 0,
                          full=delta['full'][2] <= .1*stats[b]['full'],
                          peer=delta['peer'][2] <= .5)
            pairs[a+'-'+b] = dict(delta=delta, saved_pct=round(saved, 3), checks=checks,
                                   differing=sum(x['early'] != y['early']
                                                 for x, y in zip(measures[a], measures[b])))
        report[str(cap)] = dict(stats=stats, pairs=pairs)
    tight = report['208']
    report['pressure'] = (tight['stats']['eager']['hit'] >= (14 if repeat else 10)
                          and (repeat or report['384']['stats']['eager']['hit'] <= 2))
    report['distinct'] = tight['pairs']['reserve-free']['differing'] >= (8 if repeat else 6)
    report['passes'] = report['pressure'] and report['distinct'] and all(
        all(tight['pairs'][pair]['checks'].values()) for pair in ('reserve-free', 'reserve-eager'))
    return report


def load(arch, repeat=False):
    prefix = 'query-balanced' if repeat else 'query'
    parts = [json.loads(Path(__file__).with_name(f'{prefix}-1-{arch}-{i}.json').read_text())
             for i in range(1, 5)]
    require(all(p['meta'] == parts[0]['meta'] and p['meta']['arch'] == arch for p in parts),
            'mixed runs')
    return dict(meta=parts[0]['meta'], rows=[r for p in parts for r in p['rows']])


if __name__ == '__main__':
    for arch in ('x86_64', 'aarch64'):
        for repeat in (False, True):
            print(arch, repeat, json.dumps(evaluate(load(arch, repeat), repeat), indent=2))
