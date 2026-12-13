"""Two Linux experiments: exit observation under a held writer, and launch cost."""
import argparse
import json
import os
from pathlib import Path
import platform
import random
import statistics
import subprocess
import sys
import tempfile
import time

from axiom_core import Lifecycle, Observe, exit_watch, supervise, wait_events

WORKER = """
import os, time
os.write(1, b'r')
if os.read(0, 1) != b'g':
    os._exit(125)
time.sleep(.012)
os.write(1, time.monotonic_ns().to_bytes(8, 'little'))
os._exit(0)
"""
START = """
import os, sys, time
entered = time.monotonic_ns()
with open(sys.argv[1], 'wb') as f:
    f.write(entered.to_bytes(8, 'little'))
os._exit(0)
"""
CASES = ('normal_poll', 'normal_pidfd', 'held_poll', 'held_pidfd')
LAUNCHES = ('direct', 'poll', 'pidfd')


def exit_case(case):
    condition, mode = case.split('_')
    r, w = os.pipe()
    try:
        with subprocess.Popen([sys.executable, '-I', '-S', '-c', WORKER],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              pass_fds=(w,)) as proc:
            try:
                if condition == 'normal':
                    os.close(w)
                    w = None
                if proc.stdout.read(1) != b'r':
                    raise RuntimeError('worker failed to start')
                events = []
                task = Lifecycle(Observe(), events.append)
                with exit_watch(proc, r, mode) as watch:
                    task.event('plan')
                    released = time.monotonic_ns()
                    proc.stdin.write(b'g')
                    proc.stdin.flush()
                    rc = wait_events(proc, r, watch, task, events.append)
                    observed = time.monotonic_ns()
                stamp = proc.stdout.read()
                if rc or len(stamp) != 8 or len(events) != 1:
                    raise RuntimeError('invalid exit trial')
                before_exit = int.from_bytes(stamp, 'little')
                if not released <= before_exit <= observed:
                    raise RuntimeError('clock order')
                return {'work_ns': before_exit-released, 'tail_ns': observed-before_exit}
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
    finally:
        os.close(r)
        if w is not None:
            os.close(w)


def launch_case(mode, directory):
    stamp = directory / 'start'
    cmd = [sys.executable, '-I', '-S', '-c', START, str(stamp)]
    events = []
    start = time.monotonic_ns()
    if mode == 'direct':
        rc = subprocess.call(cmd)
    else:
        rc = supervise(cmd, Observe(), events.append, lambda pid, first: None, exit_mode=mode)
    end = time.monotonic_ns()
    raw = stamp.read_bytes()
    stamp.unlink()
    expected = [] if mode == 'direct' else ['plan', 'done']
    if rc or len(raw) != 8 or [e['phase'] for e in events] != expected:
        raise RuntimeError('invalid launch trial')
    entered = int.from_bytes(raw, 'little')
    if not start <= entered <= end:
        raise RuntimeError('clock order')
    return {'entry_ns': entered-start, 'total_ns': end-start}


def summary(rows):
    def median_ms(seq):
        return round(statistics.median(seq) / 1e6, 4)

    def delta(key, a, b):
        return median_ms(r[a][key]-r[b][key] for r in rows)

    return {
        'tail_ms': {case: median_ms(r[case]['tail_ns'] for r in rows) for case in CASES},
        'paired_pidfd_minus_poll_ms': {
            c: delta('tail_ns', c+'_pidfd', c+'_poll') for c in ('normal', 'held')},
        'entry_ms': {m: median_ms(r[m]['entry_ns'] for r in rows) for m in LAUNCHES},
        'total_ms': {m: median_ms(r[m]['total_ns'] for r in rows) for m in LAUNCHES},
        'paired_entry_minus_direct_ms': {
            m: delta('entry_ns', m, 'direct') for m in LAUNCHES[1:]},
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--blocks', type=int, default=32)
    p.add_argument('--seed', type=int, default=42)
    args = p.parse_args()
    if args.blocks < 1:
        p.error('at least one block required')
    rng = random.Random(args.seed)
    cases = CASES + LAUNCHES
    with tempfile.TemporaryDirectory() as temp:
        def trial(case):
            return exit_case(case) if case in CASES else launch_case(case, Path(temp))

        for case in cases:
            trial(case)
        rows = [{c: trial(c) for c in rng.sample(cases, len(cases))} for _ in range(args.blocks)]
    print(json.dumps(dict(protocol='exit-watch-1', seed=args.seed, kernel=platform.release(),
                          python=platform.python_version(), arch=platform.machine(),
                          blocks=rows, summary=summary(rows)), indent=2))


if __name__ == '__main__':
    main()
