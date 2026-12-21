"""Independent replay of a measured SQLite wave and paired, stratified estimates."""
import json
from pathlib import Path
import random
from statistics import fmean, median

from benchmark.live_refine import (ARMS, BATCH, BLOCKS, CAP, CLASS, FIELDS, SCALES, SEED,
                                   TIMEOUT_US, UNIT_US, answers_for, q, require, schedule)

PAIRS = (('ask', 'exact'), ('ask_cost', 'exact_cost'), ('ask', 'tier'), ('ask', 'plain'),
         ('ask', 'wait'), ('drop', 'ask'), ('exact', 'wait'))
TIMES = ('first', 'full', 'peer', 'ipc')


class Verify:
    def __init__(self, row):
        self.sizes = row['sizes']
        self.arm = row['arm']
        self.calls = self.octets = self.precise = self.delay = 0
        self.failed = False
        self.bounds = [(1, 6143)]*6
        initial = row['initial']
        if self.arm in ('initial', 'wait', 'plain'):
            require(initial == [], 'unexpected handshake')
            return
        if self.arm in ('exact', 'exact_cost'):
            if self.check(initial, BATCH, self.sizes):
                self.bounds = [(v, v) for v in self.sizes]
        else:
            bins = [0 if v <= 512 else 1 if v <= 1536 else 2 for v in self.sizes]
            packed = sum(v*4**i for i, v in enumerate(bins))
            if self.check(initial, CLASS, [packed]):
                options = ([(384, 384), (1280, 1280), (2560, 2560)] if self.arm == 'tier'
                           else [(1, 512), (513, 1536), (1537, 6143)])
                self.bounds = [options[i] for i in bins]

    def check(self, packet, key, answer):
        code, us, values = packet
        require(not self.failed and code == key and us >= 0, 'wrong request')
        self.calls += 1
        self.octets += 1 + 2*len(values)
        self.delay += us
        if values == []:
            require(us >= TIMEOUT_US, 'premature timeout')
            self.failed = True
            return False
        require(values == answer and (self.arm != 'drop' or key == CLASS), 'wrong answer')
        if key != CLASS:
            self.precise += len(values)
            if self.arm.endswith('_cost'):
                require(us >= UNIT_US*len(values), 'missing lookup cost')
        return True

    def decision(self, trace, pending, active, queued, events, final):
        for j, sample in enumerate(trace):
            current, counter, *packets = sample
            require(current > 0 and events <= counter <= final, 'invalid memory counters')
            events = counter
            if not pending or self.arm == 'initial':
                n = queued
            elif self.arm == 'wait' or self.failed:
                n = 0
            else:
                def limit(side):
                    rows = sum(self.bounds[i][side] for i in pending)
                    return sum(current + (rows + (active+k)*6144)*4096 <= CAP*q.MIB
                               for k in range(1, queued+1))
                n = limit(0)
                if n != limit(1):
                    require(len(packets) == 1, 'missing refinement')
                    i = min(pending, key=lambda k: (self.bounds[k][0]-self.bounds[k][1], k))
                    if self.check(packets[0], i, [self.sizes[i]]):
                        self.bounds[i] = (self.sizes[i], self.sizes[i])
                        continue
                    require(j == len(trace)-1, 'request after timeout')
                    return 0, events
            require(not packets and j == len(trace)-1, 'unnecessary refinement')
            return n, events
        raise RuntimeError('missing fresh observation')


def replay(row):
    warm, cold, end = [row[k] for k in ('warm', 'cold', 'end')]
    for point in (warm, cold, end):
        require(len(point) == 8 and min(point) >= 0 and not (point[3] or point[5] or point[6]),
                'swap or OOM')
    require(warm[0] >= 276*q.MIB and warm[1] <= 160*q.MIB and 0 <= row['partial'] <= 6
            and warm[4] <= cold[4] <= end[4], 'bad warm state')
    v = Verify(row)
    scans, order = row['scans'], row['order']
    require(len(scans) == 6 and row['thaw'] >= 0, 'bad cohort')
    for s in scans:
        require(len(s) == 8 and s == sorted(s) and s[0] >= row['thaw']+v.delay, 'bad clock')
    sent = [scans[i][0] for i in order]
    require(sent == sorted(sent) and sent[-1] <= min(s[3] for s in scans), 'launch order')
    pending, active, backlog = set(order), set(), []
    stage = [0]*5
    index, previous, events = 0, sent[-1], cold[4]
    for t, phase, i in sorted((s[k], k, i) for i, s in enumerate(scans) for k in (3, 7)):
        require(t >= previous, 'overlapping controller operations')
        previous = t
        if phase == 3:
            pending.remove(i)
            backlog.append(i)
        else:
            require(i in active, 'unreleased full query')
            active.remove(i)
        if not backlog:
            continue
        require(index < len(row['decisions']), 'missing decision')
        who, count, trace = row['decisions'][index]
        index += 1
        before = v.delay
        n, events = v.decision(trace, pending, len(active), len(backlog), events, end[4])
        previous += v.delay-before
        require(i == who and count == n, 'wrong admission')
        if pending:
            stage[5-len(pending)] += n
        for _ in range(n):
            j = backlog.pop(0)
            require(scans[j][4] >= previous, 'launch before decision')
            previous = scans[j][4]
            active.add(j)
    require(index == len(row['decisions']) and not (pending or active or backlog),
            'incomplete wave')
    first, full = (max(s[k] for s in scans) for k in (3, 7))
    count, tail = row['count'], row['tail']
    require(count == max(250, (full+1999)//2000) and len(tail) == 1+count//100
            and sorted(tail) == tail and tail[0] > 0, 'bad service window')
    return dict(first=first/1000, full=full/1000, peer=tail[0]/1000, ipc=v.delay/1000,
                packets=v.calls, bytes=v.octets, precise=v.precise, timeout=int(v.failed),
                hit=int(end[4] > cold[4]), extended=int(full > 500000), probes=count,
                profile=tuple(stage), asked=int(v.calls > int(bool(row['initial']))))


def interval(values, draws):
    samples = sorted(fmean(values[i] for i in idx) for idx in draws)
    return [round(x, 6) for x in (fmean(values), samples[249], samples[9749])]


def evaluate(bundle):
    meta, raw = bundle['meta'], bundle['rows']
    require(meta['fields'] == list(FIELDS) and meta['cap'] == CAP
            and meta['unit'] == UNIT_US and meta['timeout'] == TIMEOUT_US, 'schema')
    require(meta['answers'] == {str(k): list(v) for k, v in answers_for(True).items()},
            'SQL answer mismatch')
    require(all(len(r) == len(FIELDS) for r in raw)
            and [tuple(r[:4]) for r in raw] == list(schedule()), 'assignment or missing trial')
    groups = {arm: [] for arm in ('initial', *ARMS)}
    for r in raw:
        groups[r[1]].append(replay(dict(zip(FIELDS, r))))
    levels = [min(r[3])*8//256 for r in raw if r[1] == 'initial']
    strata = [[i for i, scale in enumerate(levels) if scale == s] for s in SCALES]
    require(all(len(g) == 4 for g in strata), 'unbalanced')
    rng = random.Random(SEED)
    draws = [[i for g in strata for i in rng.choices(g, k=4)] for _ in range(10000)]
    stats, pairs = {}, {}
    for arm, rows in groups.items():
        stats[arm] = dict(mean={k: round(fmean(r[k] for r in rows), 6) for k in TIMES},
                          median={k: round(median(r[k] for r in rows), 6) for k in TIMES},
                          **{k: sum(r[k] for r in rows) for k in rows[0]
                             if k not in TIMES and k != 'profile'})
    pressure = stats['initial']['hit'] >= 14
    for a, b in PAIRS:
        left, right = groups[a], groups[b]
        delta = {k: interval([v[k]-w[k] for v, w in zip(left, right)], draws) for k in TIMES}
        equal = sum(v['profile'] == w['profile'] for v, w in zip(left, right))
        pair = dict(delta=delta, equal=equal)
        if b in ('exact', 'exact_cost'):
            checks = dict(pressure=pressure, aligned=equal >= 14,
                          precise=stats[a]['precise']*5 <= stats[b]['precise']*3,
                          complete=stats[a]['timeout'] == stats[b]['timeout'] == 0,
                          first=delta['first'][2] <= .1*stats[b]['mean']['first'],
                          full=delta['full'][2] <= .1*stats[b]['mean']['full'],
                          peer=delta['peer'][2] <= .5)
            pair.update(checks=checks, passes=all(checks.values()))
        pairs[a+'-'+b] = pair
    return dict(stats=stats, pairs=pairs)


def load(arch):
    parts = [json.loads(Path(__file__).with_name(f'live-1-{arch}-{i}.json').read_text())
             for i in range(1, 7)]
    require(all(p['meta'] == parts[0]['meta'] and p['meta']['arch'] == arch
                and len(p['rows']) == 24 for p in parts), 'mixed or incomplete parts')
    return dict(meta=parts[0]['meta'], rows=[r for p in parts for r in p['rows']])


if __name__ == '__main__':
    for arch in ('x86_64', 'aarch64'):
        print(arch, json.dumps(evaluate(load(arch)), indent=2))
