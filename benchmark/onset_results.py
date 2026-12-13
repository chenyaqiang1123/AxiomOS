"""Offline analysis for the preregistered 50 ms CPU-weight comparison."""
import json
import math
from pathlib import Path
import random
from statistics import median
import sys

from benchmark.onset import BLOCKS, COUNT, LOADS, PERIOD, POLICIES, SEED, STEP, schedule, sizes
from benchmark.weights import require
from benchmark.weight_results import paired


def validate(bundle):
    meta, rows = bundle['meta'], bundle['rows']
    require(len(meta['ns']) == 7 and all(math.isfinite(x) and x > 0 for x in meta['ns'])
            and meta['sizes'] == sizes(median(meta['ns'])), 'invalid calibration')
    require(len(set(meta['cores'])) == len(meta['cores']) == 2, 'wrong placement')
    require([(r['block'], r['load'], r['policy']) for r in rows] == list(schedule()),
            'incomplete or reordered run')
    for r in rows:
        require(tuple(r['weights']) == POLICIES[r['policy']], 'wrong weights')
        require(0 <= r['both'] <= r['samples'] <= 49 and r['samples'] > 0, 'invalid sampling')
        require(r['baseline_at'] < r['at'] <= r['switch'] <= r['written']
                and r['at'] >= STEP and 0 <= r['begin'] < r['end'], 'invalid timing')
        require(len(r['cpu']) == 2 and min(r['cpu']) >= 0
                and r['task_cpu'] > 0 and r['svc_cpu'] > 0, 'invalid CPU accounting')
        q, lat = r['queue'], r['latency']
        require(len(q) == len(lat) == COUNT and all(0 <= a <= b for a, b in zip(q, lat))
                and all(x <= PERIOD + y for x, y in zip(lat, q[1:])), 'invalid request trace')


def metrics(r):
    return dict(task_ms=r['cpu'][0] * STEP / r['at'] / 1000,
                service_ms=r['cpu'][1] * STEP / r['at'] / 1000,
                elapsed_ms=r['end'] / 1000, p99_ms=sorted(r['latency'])[98] / 1000,
                queue99_ms=sorted(r['queue'])[98] / 1000,
                both_pct=100 * r['both'] / r['samples'],
                offered_pct=100 * r['svc_cpu'] / (PERIOD * COUNT))


def backlog(row, t=STEP):
    """Scheduled by the cutoff, but incomplete, including any in service."""
    return sum(i * PERIOD <= t < i * PERIOD + latency
               for i, latency in enumerate(row['latency']))


def decision(high, interaction):
    return dict(transfer=high['task_ms'][1] > 2 and interaction[1] > 0,
                advance=high['elapsed_ms'][2] < 0 and high['p99_ms'][2] <= PERIOD / 1000)


def summarize(bundle):
    validate(bundle)
    rows = bundle['rows']
    rng = random.Random(SEED)
    draws = [rng.choices(range(BLOCKS), k=BLOCKS) for _ in range(10000)]
    timing = dict(late_baseline=sum(r['baseline_at'] > 0 for r in rows),
                  late_read=sum(r['at'] > 52000 for r in rows),
                  beyond_window=sum(r['end'] > PERIOD * COUNT for r in rows),
                  sparse=sum(r['samples'] < 45 for r in rows),
                  missed=sum(49-r['samples'] for r in rows),
                  max_read_us=max(r['at'] for r in rows),
                  max_written_us=max(r['written'] for r in rows))
    medians, differences, gains = {}, {}, {}
    for load in LOADS:
        key = str(load)
        medians[key], differences[key] = {}, {}
        groups = {}
        for policy in POLICIES:
            # The validated schedule guarantees one row per block in block order.
            points = [metrics(r) for r in rows if r['load'] == load and r['policy'] == policy]
            groups[policy] = {k: [p[k] for p in points] for k in points[0]}
            medians[key][policy] = {k: round(median(v), 4) for k, v in groups[policy].items()}
        for policy in ('late', 'equal', 'low'):
            stats = {}
            for metric in ('task_ms', 'service_ms', 'elapsed_ms', 'p99_ms', 'queue99_ms'):
                diff = [a-b for a, b in zip(groups['early'][metric], groups[policy][metric])]
                stats[metric] = paired(diff, draws, median)
                if policy == 'late' and metric == 'task_ms':
                    gains[load] = diff
            differences[key][policy] = stats
    interaction = paired([x-y for x, y in zip(gains[80], gains[20])], draws, median)
    # Added after seeing the main results. Keep these out of the decision.
    posthoc = {}
    for arm in POLICIES:
        high = [r for r in rows if r['load'] == 80 and r['policy'] == arm]
        finish = [max(r['end'], (COUNT-1)*PERIOD+r['latency'][-1]) for r in high]
        posthoc[arm] = dict(outstanding_at_50ms=median(map(backlog, high)),
                            all_done_ms=median(finish)/1000)
    return dict(timing=timing, medians=medians, early_minus=differences,
                posthoc_high=posthoc,
                interaction_ms=interaction, gates=decision(differences['80']['late'], interaction))


if __name__ == '__main__':
    for path in sys.argv[1:]:
        bundle = json.loads(Path(path).read_text())
        print(bundle['meta']['arch'], json.dumps(summarize(bundle), indent=2))
