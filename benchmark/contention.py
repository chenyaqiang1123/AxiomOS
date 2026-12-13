"""Linux co-location pilot. Calibrate a workload, without changing group controls."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import random
import select
import shutil
import socket
import statistics
import subprocess
import sys
import tempfile
import time

from runtime import notify

ROOT = Path(__file__).resolve().parents[1]
ARMS = ('shared_direct', 'separate_direct', 'shared_observe', 'separate_observe')
EXPECTED = b'5 policy assertions passed (native C, not BPF)\n'
REQUESTS = 100
BUILDS = 5


def job():
    reporting = 'AXIOM_EVENT_FD' in os.environ
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / 'test_policy'
        print('ready', flush=True)
        for _ in range(BUILDS):
            if reporting:
                notify('wait', hints=dict(version=1, dependency='local_child',
                                          local_compute_expected=True, concurrency_hint=1))
            subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror',
                            ROOT / 'kernel/test_policy.c', '-o', target],
                           check=True, timeout=20)
            if reporting:
                notify('test')
            if subprocess.check_output([target], timeout=5) != EXPECTED:
                raise RuntimeError('wrong policy result')
        print(time.monotonic_ns(), flush=True)


def serve(fd):
    with socket.socket(fileno=fd) as sock:
        sock.settimeout(30)
        while sock.recv(1):
            sock.sendall(hashlib.sha256(b'axiom' * 20000).digest())


def request(sock, expected):
    start = time.monotonic_ns()
    sock.sendall(b'x')
    data = bytearray()
    while len(data) < len(expected):
        chunk = sock.recv(len(expected)-len(data))
        if not chunk:
            raise RuntimeError('short service response')
        data.extend(chunk)
    stop = time.monotonic_ns()
    if data != expected:
        raise RuntimeError('wrong service response')
    return stop-start, stop


def trial(arm, cpus, sock, expected, directory):
    where, mode = arm.split('_')
    cpu = cpus[0] if where == 'shared' else cpus[1]
    cmd = [sys.executable, '-m', 'benchmark.contention', '--job']
    log = directory / 'events.jsonl'
    if mode == 'observe':
        cmd = [sys.executable, 'runtime.py', '--backend', 'observe',
               '--event-log', str(log), '--', *cmd]
    env = os.environ.copy()
    env.pop('AXIOM_EVENT_FD', None)
    launched = time.monotonic_ns()
    with subprocess.Popen(['taskset', '-c', str(cpu), *cmd], cwd=ROOT, env=env,
                          stdout=subprocess.PIPE) as proc:
        try:
            if not select.select([proc.stdout], [], [], 15)[0] or proc.stdout.readline() != b'ready\n':
                raise RuntimeError('build driver did not become ready')
            samples = []
            for _ in range(REQUESTS):
                duration, last = request(sock, expected)
                samples.append(duration)
                time.sleep(.001)
            if proc.wait(timeout=60):
                raise RuntimeError('build driver failed')
            done = time.monotonic_ns()
            if int(proc.stdout.readline()) < last:
                raise RuntimeError('sampling window exceeds build loop')
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
    result = dict(build_wall_ns=done-launched, request_ns=samples)
    if mode == 'observe':
        events = [json.loads(line) for line in log.read_text().splitlines()]
        log.unlink()
        phases = ['plan'] + ['wait', 'test'] * BUILDS + ['done']
        if [e.get('phase') for e in events] != phases or any(e['applied'] for e in events):
            raise RuntimeError('invalid observer stream')
        if any(e.get('hints', {}).get('dependency') != 'local_child'
               for e in events if e['phase'] == 'wait'):
            raise RuntimeError('missing dependency hint')
        result['late'] = events[-1]['stream']['late']
    return result


def p99(values):
    return sorted(values)[math.ceil(len(values)*.99)-1]


def summary(rows):
    def ms(values):
        return round(statistics.median(values)/1e6, 4)
    result = {}
    for arm in ARMS:
        result[arm] = dict(median_build_ms=ms(r[arm]['build_wall_ns'] for r in rows),
                           median_block_p99_ms=ms(p99(r[arm]['request_ns']) for r in rows))
    for mode in ('direct', 'observe'):
        diffs = [p99(r['shared_'+mode]['request_ns'])-p99(r['separate_'+mode]['request_ns'])
                 for r in rows]
        result[mode+'_shared_minus_separate'] = dict(paired_p99_ms=ms(diffs),
                                                     shared_higher=sum(x>0 for x in diffs))
    for where in ('shared', 'separate'):
        diffs = [r[where + '_observe']['build_wall_ns'] - r[where + '_direct']['build_wall_ns']
                 for r in rows]
        result[where + '_observe_minus_direct'] = dict(paired_build_ms=ms(diffs),
                                                       observe_slower=sum(x > 0 for x in diffs))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--blocks', type=int, default=12)
    parser.add_argument('--seed', type=int, default=42)
    parser.add_argument('--job', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--serve', type=int, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.job:
        return job()
    if args.serve is not None:
        return serve(args.serve)
    allowed = os.sched_getaffinity(0)
    cpus = sorted(allowed)[:3]
    if len(cpus) < 3 or not shutil.which('taskset') or args.blocks < 1:
        parser.error('need three allowed CPUs, taskset and at least one block')
    rng = random.Random(args.seed)
    expected = hashlib.sha256(b'axiom'*20000).digest()
    client, server = socket.socketpair()
    with client, server, tempfile.TemporaryDirectory() as directory:
        client.settimeout(5)
        service = subprocess.Popen(['taskset', '-c', str(cpus[0]), sys.executable, '-m',
                                    'benchmark.contention', '--serve', str(server.fileno())],
                                   cwd=ROOT, pass_fds=(server.fileno(),))
        server.close()
        try:
            os.sched_setaffinity(0, {cpus[2]})
            for _ in range(10):
                request(client, expected)
            def run(arm):
                return trial(arm, cpus, client, expected, Path(directory))
            for arm in ARMS:
                run(arm)
            rows = [{a: run(a) for a in rng.sample(ARMS, len(ARMS))} for _ in range(args.blocks)]
        finally:
            client.close()
            try:
                service.wait(timeout=5)
            except subprocess.TimeoutExpired:
                service.kill()
                service.wait()
            finally:
                os.sched_setaffinity(0, allowed)
        if service.returncode:
            raise RuntimeError('service failed')
    print(json.dumps(dict(protocol='contention-1', arch=platform.machine(), seed=args.seed,
                          kernel=platform.release(), python=platform.python_version(),
                          compiler=subprocess.check_output(['cc','--version'], text=True).splitlines()[0],
                          cpus=cpus, builds_per_trial=BUILDS, requests_per_trial=REQUESTS,
                          blocks=rows, summary=summary(rows)), separators=(',',':')))


if __name__ == '__main__':
    main()
