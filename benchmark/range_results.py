"""Replay matched SQLite admissions with an independent, closed-form oracle."""
from collections import Counter
import json
from pathlib import Path
import random
from statistics import fmean, median

from benchmark.range_hints import (ARMS, BLOCKS, CAP, FIELDS, SEED, q, require,
                                   rotate, schedule)

PAIRS = [('exact', k) for k in ('shuffled', 'zero', 'one', 'free')] + [
    (k, 'one') for k in ('free', 'zero', 'shuffled')]
TIMES = ('first', 'full', 'peer')


def allowance(arm, current, pending, hints, issued, active, backlog):
    if not pending or arm == 'initial':
        return backlog
    if arm == 'one':
        return int(issued == 0 and backlog > 0)
    if arm == 'zero':
        return 0
    reserve = 0 if arm == 'free' else sum(hints[i] for i in pending)
    rows = (CAP*q.MIB-current)//4096 - reserve
    return max(0, min(backlog, rows//q.ROWS - active))


def replay(row):
    scans, order = row['scans'], row['order']
    warm, cold, end = (row[k] for k in ('warm', 'cold', 'end'))
    for snap in (warm, cold, end):
        require(len(snap) == 8 and min(snap) >= 0 and not (snap[3] or snap[5] or snap[6]),
                'swap or OOM')
    require(warm[0] >= 276*q.MIB and warm[1] <= 160*q.MIB and 0 <= row['partial'] <= q.N
            and warm[4] <= cold[4] <= end[4], 'bad warm set or pressure counters')
    require(len(scans) == q.N and row['thaw'] >= 0, 'bad group')
    for s in scans:
        require(len(s) == 8 and s == sorted(s) and s[0] >= row['thaw'], 'bad clock')
    sent = [scans[i][0] for i in order]
    require(sent == sorted(sent) and sent[-1] <= min(s[3] for s in scans), 'wrong order')
    pending, active, backlog = set(order), set(), []
    decisions, hints = row['decisions'], row['hints']
    index, previous, events, issued = 0, sent[-1], cold[4], 0
    profile = [0]*(q.N-1)
    flips = None
    for t, phase, i in sorted((s[k], k, i) for i, s in enumerate(scans) for k in (3, 7)):
        require(t >= previous, 'reply before dispatch')
        previous = t
        if phase == 3:
            pending.remove(i)
            backlog.append(i)
        else:
            require(i in active, 'full reply before admission')
            active.remove(i)
        if not backlog:
            continue
        require(index < len(decisions), 'missing decision')
        who, current, counter, count = decisions[index]
        require(who == i and current > 0 and events <= counter <= end[4], 'bad observation')
        events = counter
        n = allowance(row['arm'], current, pending, hints, issued, len(active), len(backlog))
        require(n == count, 'inconsistent admission')
        if index == 0 and row['arm'] == 'exact':
            flips = sum(allowance('shuffled', current, pending, rotate(hints, shift), 0, 0, 1)
                        != n for shift in range(1, q.N))
        if pending:
            profile[q.N-len(pending)-1] += n
        for _ in range(n):
            j = backlog.pop(0)
            require(scans[j][4] >= previous, 'out of order dispatch')
            previous = scans[j][4]
            active.add(j)
            issued += 1
        index += 1
    require(index == len(decisions) and issued == q.N
            and not (pending or active or backlog), 'incomplete wave')
    first, full = (max(s[k] for s in scans) for k in (3, 7))
    count, tail = row['count'], row['tail']
    require(count == max(250, (full+1999)//2000) and len(tail) == 1+count//100
            and sorted(tail) == tail and tail[0] > 0, 'bad service window')
    return dict(first=first/1000, full=full/1000, peer=tail[0]/1000, profile=tuple(profile),
                hit=int(end[4] > cold[4]), extended=int(full > 500000), calls=count,
                flips=flips)


def interval(values, draws):
    samples = sorted(fmean(values[i] for i in idx) for idx in draws)
    return [round(x, 5) for x in (fmean(values), samples[249], samples[9749])]


def evaluate(bundle):
    meta, raw = bundle['meta'], bundle['rows']
    require(meta['cap'] == CAP and meta['fields'] == list(FIELDS), 'wrong schema')
    answers = {str(n): list(v) for n, v in q.expected(q.series()).items()}
    require(meta['answers'] == answers, 'changed answers')
    require(all(len(r) == len(FIELDS) for r in raw)
            and [tuple(r[:5]) for r in raw] == list(schedule()), 'wrong trial or hints')
    groups = {a: [] for a in ('initial', *ARMS)}
    for r in raw:
        groups[r[1]].append(replay(dict(zip(FIELDS, r))))
    rng = random.Random(SEED)
    draws = [rng.choices(range(BLOCKS), k=BLOCKS) for _ in range(10000)]
    stats, pairs = {}, {}
    for arm, rows in groups.items():
        profiles = Counter(','.join(map(str, r['profile'])) for r in rows)
        stats[arm] = dict(mean={k: round(fmean(r[k] for r in rows), 5) for k in TIMES},
                          median={k: round(median(r[k] for r in rows), 5) for k in TIMES},
                          profiles=dict(profiles),
                          **{k: sum(r[k] for r in rows) for k in ('hit', 'extended', 'calls')})
    for a, b in PAIRS:
        left, right = groups[a], groups[b]
        delta = {k: interval([v[k]-w[k] for v, w in zip(left, right)], draws) for k in TIMES}
        saved = -100*delta['first'][0]/stats[b]['mean']['first']
        changed = sum(v['profile'] != w['profile'] for v, w in zip(left, right))
        checks = dict(actions=changed >= 5, first=saved >= 10 and delta['first'][2] < 0,
                      full=delta['full'][2] <= .1*stats[b]['mean']['full'],
                      peer=delta['peer'][2] <= .5)
        pairs[a+'-'+b] = dict(delta=delta, saved_pct=round(saved, 3), changed=changed,
                              checks=checks, passed=all(checks.values()))
    pressure = stats['initial']['hit'] >= 17
    primary = pressure and pairs['exact-shuffled']['passed']
    stronger = primary and all(pairs['exact-'+arm]['passed'] for arm in ('one', 'zero', 'free'))
    return dict(stats=stats, pairs=pairs, pressure=pressure, primary=primary, stronger=stronger,
                first_flips=sum(v['flips'] for v in groups['exact']),
                first_alternatives=BLOCKS*(q.N-1))


def load(arch):
    parts = [json.loads(Path(__file__).with_name(f'range-1-{arch}-{i}.json').read_text())
             for i in range(1, 5)]
    require(all(p['meta'] == parts[0]['meta'] and p['meta']['arch'] == arch
                and len(p['rows']) == 30 for p in parts), 'mixed or incomplete parts')
    return dict(meta=parts[0]['meta'], rows=[r for p in parts for r in p['rows']])


if __name__ == '__main__':
    for arch in ('x86_64', 'aarch64'):
        print(arch, json.dumps(evaluate(load(arch)), indent=2))
