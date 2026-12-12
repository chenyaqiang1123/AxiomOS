"""Run from the repository root with python3 -m benchmark.pilot."""
import argparse
import json
import os
import platform
import random
import statistics
import subprocess
import sys
import time

ARMS = ('direct', 'observe', 'affinity')
EXPECTED = ['plan', 'compile', 'test', 'wait', 'compile', 'done']


def trial(arm):
    cmd = [sys.executable, '-m', 'benchmark.workload']
    if arm != 'direct':
        cmd = [sys.executable, 'runtime.py', '--backend', arm, '--', *cmd]
    env = os.environ.copy()
    env.pop('AXIOM_EVENT_FD', None)
    start = time.monotonic_ns()
    proc = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=15)
    elapsed = time.monotonic_ns() - start
    proc.check_returncode()
    events = [json.loads(line) for line in proc.stdout.splitlines()]
    if [e.get('phase') for e in events] != ([] if arm == 'direct' else EXPECTED):
        raise RuntimeError(f'{arm}: incomplete or unexpected phase stream')
    if arm == 'observe' and any(e['applied'] for e in events):
        raise RuntimeError('unexpected control in observe mode')
    if arm == 'affinity':
        cpus = sorted(os.sched_getaffinity(0))
        for event in events[:-1]:
            target = cpus[:1] if event['phase'] == 'wait' else cpus
            if event['applied']['cpus'] != target:
                raise RuntimeError('unexpected CPU mask')
    return elapsed


def summarize(rows):
    med = statistics.median
    return {
        'median_ms': {a: med(r[a] for r in rows) / 1e6 for a in ARMS},
        'paired_median_delta_ms': {
            f'{a}_minus_{b}': med(r[a] - r[b] for r in rows) / 1e6
            for a, b in [('observe', 'direct'), ('affinity', 'observe'),
                         ('affinity', 'direct')]
        }
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--blocks', type=int, default=12)
    parser.add_argument('--seed', type=int, default=42)
    args = parser.parse_args()
    if args.blocks < 1:
        parser.error('need at least one block')
    rng = random.Random(args.seed)
    rows = []
    for arm in ARMS:
        trial(arm)
    for _ in range(args.blocks):
        order = rng.sample(ARMS, len(ARMS))
        rows.append({a: trial(a) for a in order})
    print(json.dumps(dict(protocol='pilot-1', seed=args.seed,
                          kernel=platform.release(), arch=platform.machine(),
                          python=platform.python_version(),
                          allowed_cpus=len(os.sched_getaffinity(0)),
                          blocks_ns=rows, **summarize(rows)), indent=2))


if __name__ == '__main__':
    main()
