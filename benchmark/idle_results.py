"""Recompute block-paired waiting costs from the archived per-trial observations."""
from functools import lru_cache
import json
from pathlib import Path
import random
from statistics import fmean
import sys

from benchmark.idle_state import (BLOCKS, CHECK, PREPARE, SEED, WAITS, ARMS,
                                  expected, require, schedule)

METRICS = ('mib_seconds', 'resume_ms', 'peer_p99_ms', 'total_cpu_ms',
           'worker_cpu_ms', 'control_ms')
RATES = (0, 1, 5, 10, 20)


def check(row):
    w, arm = row['wait'], row['arm']
    require(w in WAITS and arm in ARMS, 'bad condition')
    tail, anon = row['peer_tail'], row['anon']
    require(row['count'] == 350 and len(tail) == 5 and sorted(tail) == tail
            and min(tail) > 0, 'incomplete peer')
    require(len(anon) == w // 10000 and min(anon) >= 0 and row['before'] >= 12288,
            'invalid footprint')
    require(row['done'] > max(w, row['origin']) and row['cpu'] > 0
            and row['control'] > 0 and row['lag'] >= 0, 'bad times')
    gone, began, admitted = (row[k] for k in ('gone', 'began', 'admitted'))
    short = w == WAITS[0]
    early = arm == 'hint' and not short or arm == 'inverse' and short
    timed = arm == 'timer' and not short
    if early or timed or arm == 'drop':
        require(None not in (gone, began, admitted), 'missing restart')
        due = PREPARE if not short and arm != 'drop' else w
        require(gone >= (CHECK if timed else row['origin']) and began >= max(gone, due)
                and max(w, began) <= admitted < row['done'], 'bad restart order')
        for i, size in enumerate(anon):
            t = i * 10000 + 5000
            if t < gone and (not timed or t >= CHECK):
                require(size == row['before'], 'missing exit charge')
            if gone <= t < due:
                require(size == 0, 'resident after exit')
    else:
        require((gone, began, admitted) == (None, None, None), 'unexpected restart')


def metrics(row):
    check(row)
    # Rank 347 of 350 is the second of the five largest.
    return (sum(row['anon']) * .01 / 1024, (row['done']-row['wait']) / 1000,
            row['peer_tail'][1] / 1000, (row['cpu']+row['control']) / 1000,
            row['cpu']/1000, row['control']/1000)


@lru_cache(maxsize=1)
def samples():
    rng = random.Random(SEED)
    return [rng.choices(range(BLOCKS), k=BLOCKS) for _ in range(10000)]


def interval(values):
    ordered = sorted(sum(values[i] for i in indices)/BLOCKS for indices in samples())
    return [round(x, 6) for x in (fmean(values), ordered[249], ordered[9749])]


def evaluate(bundle):
    rows, meta = bundle['rows'], bundle['meta']
    require(meta['digest'] == expected() and len(set(meta['cpus'])) == 2, 'wrong fixture')
    keys = [(r['block'], r['wait'], r['arm']) for r in rows]
    require(keys == list(schedule()), 'wrong schedule')
    raw = {key: metrics(r) for key, r in zip(keys, rows)}
    means = {}
    for w in WAITS:
        means[str(w)] = {
            a: {name: round(fmean(raw[b, w, a][m] for b in range(BLOCKS)), 6)
                for m, name in enumerate(METRICS)} for a in ARMS}
    outside = sum(r['done'] > 350000 for r in rows)
    lag = [r['lag'] for r in rows]
    baseline = fmean(raw[b, w, 'timer'][0] for b in range(BLOCKS) for w in WAITS)
    contrasts = {}
    for rate in RATES:
        p = rate/100
        delta = {}
        for m, name in enumerate(METRICS[:4]):
            values = [fmean((1-p)*raw[b,w,'hint'][m] + p*raw[b,w,'inverse'][m]
                            - raw[b,w,'timer'][m] for w in WAITS) for b in range(BLOCKS)]
            delta[name] = interval(values)
        saved = -delta['mib_seconds'][0] / baseline
        passes = (not outside and saved >= .10 and delta['mib_seconds'][2] < 0
                  and delta['resume_ms'][2] <= 2 and delta['peer_p99_ms'][2] <= .5
                  and delta['total_cpu_ms'][2] <= 5)
        contrasts[str(rate)] = dict(delta=delta, saved_pct=round(saved*100, 3),
                                    passes=passes)
    return dict(means=means, timer_mib_seconds=round(baseline, 6),
                max_lag_us=max(lag), late_over_5ms=sum(x > 5000 for x in lag),
                outside=outside, contrasts=contrasts)


def load(arch):
    prefix = Path(__file__).parent
    parts = [json.loads((prefix / f'idle-1-{arch}-{i}.json').read_text())
             for i in (1, 2)]
    require(parts[0]['meta'] == parts[1]['meta'] and parts[0]['meta']['arch'] == arch,
            'mixed archives')
    return dict(meta=parts[0]['meta'], rows=parts[0]['rows'] + parts[1]['rows'])


if __name__ == '__main__':
    for arch in sys.argv[1:] or ['x86_64', 'aarch64']:
        print(arch, json.dumps(evaluate(load(arch)), indent=2))
