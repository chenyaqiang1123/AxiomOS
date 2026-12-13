"""Paired launch costs for a short job in a trusted local Linux checkout."""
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

from axiom_core import Observe, event_sink, supervise
from benchmark.contention import BUILDS
from lifecycle import POLICIES
from runtime import observe_command

ROOT = Path(__file__).resolve().parents[1]
ARMS = ('direct', 'idle', 'events', 'sampled', 'native', 'cli', 'cli_native')
DIFFS = (('idle', 'direct'), ('events', 'idle'), ('sampled', 'events'),
         ('sampled', 'native'), ('cli', 'sampled'), ('cli', 'cli_native'),
         ('native', 'direct'), ('cli', 'native'))
COUNT = 32
PROGRAM = r"""
import os, sys, time
fd = int(os.environ['AXIOM_EVENT_FD']) if sys.argv[1] == 'report' else None
for i in range(int(sys.argv[2])):
    if fd is not None:
        os.write(fd, b'{"phase":"test"}\n')
    time.sleep(.001)
"""


BUILD_PROGRAM = """
import contextlib, io, os, sys
from benchmark.contention import job
if sys.argv[1] == 'silent':
    os.environ.pop('AXIOM_EVENT_FD', None)
with contextlib.redirect_stdout(io.StringIO()):
    job()
"""


def compile_gate(target):
    subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror', '-O2',
                    ROOT / 'native/gate.c', '-o', target], check=True)


def trial(arm, gate, build=False):
    log = gate.parent / 'trial.jsonl'
    reporting = arm not in ('direct', 'idle')
    command = [sys.executable, '-I', '-S', '-c', PROGRAM,
               'report' if reporting else 'silent', str(COUNT)]
    if build:
        command = [sys.executable, '-c', BUILD_PROGRAM, 'report' if reporting else 'silent']
    native = str(gate) if arm in ('native', 'cli_native') else None
    if arm.startswith('cli'):
        command = [sys.executable, str(ROOT / 'runtime.py'), '--backend', 'observe',
                   '--event-log', str(log), *(['--native-gate', native] if native else []),
                   '--', *command]
    start = time.monotonic_ns()
    if arm == 'direct' or arm.startswith('cli'):
        subprocess.run(command, check=True)
    elif arm in ('idle', 'events'):
        with event_sink(log) as emit:
            if supervise(command, Observe(), emit, lambda *_: None, POLICIES, passthrough=True):
                raise RuntimeError('workload failed')
    elif observe_command(command, log, native_gate=native):
        raise RuntimeError('workload failed')
    row = dict(elapsed_ns=time.monotonic_ns()-start)
    if arm != 'direct':
        records = [json.loads(line) for line in log.read_text().splitlines()]
        log.unlink()
        expected = ['wait', 'test'] * BUILDS if build else ['test'] * COUNT
        count = len(expected) if reporting else 0
        phases = ['plan'] + expected[:count] + ['done']
        if [r.get('phase') for r in records] != phases or any(r['applied'] for r in records):
            raise RuntimeError('invalid observation')
        stats = records[-1]['stream']
        if stats['received'] != count or stats['rejected'] or stats['drain'] != 'eof':
            raise RuntimeError('incomplete stream')
        row.update(late=stats['late'], sampled=sum(r['telemetry'] is not None
                                                  for r in records[1:-1]))
    return row


def summary(blocks):
    def median_ms(durations):
        return round(statistics.median(durations)/1e6, 4)
    result = {arm: median_ms(row[arm]['elapsed_ns'] for row in blocks) for arm in ARMS}
    for a, b in DIFFS:
        delta = [row[a]['elapsed_ns']-row[b]['elapsed_ns'] for row in blocks]
        result[a+'_minus_'+b] = dict(ms=median_ms(delta), positive=sum(x > 0 for x in delta))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build', action='store_true', help='use the five-build workload')
    parser.add_argument('--seed', type=int, default=42)
    parser.add_argument('--blocks', type=int, default=32)
    args = parser.parse_args()
    if args.blocks < 1 or not os.path.isabs(sys.executable):
        parser.error('positive block count and absolute interpreter required')
    rng = random.Random(args.seed)
    with tempfile.TemporaryDirectory() as directory:
        gate = Path(directory) / 'gate'
        compile_gate(gate)
        for arm in ARMS:
            trial(arm, gate, args.build)
        blocks = [{a: trial(a, gate, args.build) for a in rng.sample(ARMS, len(ARMS))}
                  for _ in range(args.blocks)]
    print(json.dumps(dict(protocol='build-cost-1' if args.build else 'launch-cost-1',
                          python=platform.python_version(),
                          kernel=platform.release(), arch=platform.machine(), events=2*BUILDS if args.build else COUNT,
                          compiler=subprocess.check_output(['cc', '--version'], text=True).splitlines()[0],
                          seed=args.seed, blocks=blocks, summary=summary(blocks)), indent=2))


if __name__ == '__main__':
    main()
