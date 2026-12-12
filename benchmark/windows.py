"""Barrier sampling and single-thread CPU attribution experiments for Linux."""
import argparse
import json
import os
import platform
import random
import select
import statistics
import subprocess
import sys
import time

from attribution import reconcile
from runtime import open_stat, thread_sched_cpu_ns

DEMAND_MS = [5, 20, 55, 0]
TICKS = os.sysconf('SC_CLK_TCK')


def burn(ms):
    if not ms:
        time.sleep(.015)
        return
    end = time.thread_time_ns() + ms * 1_000_000
    while time.thread_time_ns() < end:
        pass


def worker():
    for line in sys.stdin:
        burn(int(line))
        print(time.process_time_ns(), flush=True)


def read_ticks(pid, field):
    fields = open_stat(pid)
    offset = {'cpu_seconds': 11, 'waited_children_cpu_seconds': 13}[field]
    return int(fields[offset]) + int(fields[offset+1])


def sched_ns(pid):
    value = thread_sched_cpu_ns(pid)
    if value is None:
        raise RuntimeError('requires a readable Linux schedstat counter')
    return value


def waited():
    return read_ticks(os.getpid(), 'waited_children_cpu_seconds')


def timeline(rng):
    order = rng.sample(DEMAND_MS, len(DEMAND_MS))
    initial = waited()
    with subprocess.Popen([sys.executable, '-m', 'benchmark.windows', '--worker'],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as child:
        try:
            def checkpoint(ms):
                print(ms, file=child.stdin, flush=True)
                if not select.select([child.stdout], [], [], 5)[0]:
                    raise TimeoutError('worker checkpoint')
                return (int(child.stdout.readline()), read_ticks(child.pid, 'cpu_seconds'),
                        waited() - initial, sched_ns(child.pid))

            prev = checkpoint(0)
            intervals = []
            for ms in order:
                now = checkpoint(ms)
                intervals.append(dict(target_ms=ms, reference_ns=now[0]-prev[0],
                                      live_ticks=now[1]-prev[1], waited_ticks=now[2]-prev[2],
                                      sched_ns=now[3]-prev[3]))
                prev = now
            child.stdin.close()
            if child.wait(timeout=5):
                raise RuntimeError('worker failed')
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()
    return dict(intervals=intervals, after_wait_ticks=waited()-initial)


def shared(rng, block):
    worker_id = f'local-{block}'
    heavy = rng.choice(['A', 'B'])
    tasks = ['A', 'B'] * 2
    rng.shuffle(tasks)
    events = []
    start = time.thread_time_ns()
    for i, task in enumerate(tasks):
        first = time.thread_time_ns()
        burn(9 if task == heavy else 1)
        last = time.thread_time_ns()
        events.append(dict(worker=worker_id, event=str(i), task=task, attempt='1',
                           start_ns=first-start, end_ns=last-start))
    burn(2)  # Unlabelled overhead must remain unassigned.
    return dict(worker=worker_id, start_ns=0, end_ns=time.thread_time_ns()-start,
                slices=events)


def summary(blocks, ticks):
    intervals = [row for b in blocks for row in b['child']['intervals']]
    def mae(field, rows):
        return round(statistics.mean(abs(r[field]*1000/ticks - r['reference_ns']/1e6)
                                     for r in rows), 4)
    def sched_mae(rows):
        return round(statistics.mean(abs(r['sched_ns']-r['reference_ns']) for r in rows)/1e6, 4)

    def med(values):
        return round(statistics.median(values), 4)
    ledgers = [reconcile(b['shared']) for b in blocks]
    shares = [100 * max(x['task_ns'].values()) / sum(x['task_ns'].values())
              for x in ledgers]
    return dict(intervals=len(intervals),
                sched_mae_ms=sched_mae(intervals),
                sched_mae_by_target_ms={str(ms): sched_mae(
                    [r for r in intervals if r['target_ms'] == ms]) for ms in DEMAND_MS},
                live_mae_ms=mae('live_ticks', intervals),
                waited_mae_ms=mae('waited_ticks', intervals),
                pre_reap_nonzero_count=sum(r['waited_ticks'] != 0 for r in intervals),
                median_after_wait_ms=med(b['child']['after_wait_ticks']*1000/ticks
                                         for b in blocks),
                live_mae_by_target_ms={str(ms): mae('live_ticks',
                                       [r for r in intervals if r['target_ms'] == ms])
                                       for ms in DEMAND_MS},
                median_heavy_share_pct=med(shares),
                median_equal_split_error_pp=med(x-50 for x in shares),
                median_unknown_pct=med(100*x['unknown_ns']/x['total_ns'] for x in ledgers))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--blocks', type=int, default=24)
    p.add_argument('--seed', type=int, default=42)
    p.add_argument('--worker', action='store_true', help=argparse.SUPPRESS)
    args = p.parse_args()
    if args.worker:
        return worker()
    if args.blocks < 1:
        p.error('need at least one block')
    rng = random.Random(args.seed)
    blocks = [dict(child=timeline(rng), shared=shared(rng, i)) for i in range(args.blocks)]
    print(json.dumps(dict(protocol='windows-1', ticks_per_second=TICKS,
                          seed=args.seed, arch=platform.machine(), kernel=platform.release(),
                          python=platform.python_version(), blocks=blocks,
                          summary=summary(blocks, TICKS)), indent=2))


if __name__ == '__main__':
    main()
