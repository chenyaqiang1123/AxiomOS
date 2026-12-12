"""Build and exercise four profile artifacts and a direct baseline on Linux."""
import hashlib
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
from zipfile import ZipFile

from deploy.build import build, ROOT

NAMES = ('events', 'process', 'diagnostic', 'portable')
WORK = """
import hashlib, os, sys, time
if 'AXIOM_EVENT_FD' in os.environ:
    os.write(int(os.environ['AXIOM_EVENT_FD']), b'{"phase":"test"}\\n')
time.sleep(.05)
print(hashlib.sha256(b'axiom' * 100000).hexdigest(), file=sys.stderr)
"""


def trial(directory, name):
    command = [sys.executable, '-I', '-c', WORK]
    env = os.environ.copy()
    env.pop('AXIOM_EVENT_FD', None)
    if name != 'direct':
        command = [sys.executable, '-I', f'{name}.pyz', '--', *command]
    start = time.monotonic_ns()
    result = subprocess.run(command, cwd=directory, env=env, text=True, capture_output=True,
                            timeout=10, check=True)
    elapsed = time.monotonic_ns() - start
    if result.stderr.strip() != hashlib.sha256(b'axiom' * 100000).hexdigest():
        raise RuntimeError('workload output mismatch')
    events = [json.loads(line) for line in result.stdout.splitlines()]
    expected = [] if name == 'direct' else ['plan', 'test', 'done']
    if [e['phase'] for e in events] != expected or any(e['applied'] for e in events):
        raise RuntimeError(f'{name}: unexpected phase stream or control')
    if events:
        fields = set()
        if name != 'events':
            fields.update(['cpu_seconds', 'rss_bytes', 'waited_children_cpu_seconds'])
        if name in ('diagnostic', 'portable'):
            fields.add('leader_sched_cpu_ns')
        for event in events[:-1]:
            if set(event['telemetry'] or {}) != fields:
                raise RuntimeError(f'{name}: counters unavailable or unexpected')
    return elapsed


def summarize(rows):
    return {name: round(statistics.median(r[name] for r in rows) / 1e6, 3)
            for name in ('direct', *NAMES)}


def main():
    rng = random.Random(42)
    artifacts = {}
    with tempfile.TemporaryDirectory() as temp:
        directory = Path(temp)
        for name in NAMES:
            profile = ROOT / 'deploy' / 'profiles' / f'{name}.json'
            path = directory / f'{name}.pyz'
            digest = build(path, profile)
            if digest != build(directory / f'{name}-copy.pyz', profile):
                raise RuntimeError('build mismatch')
            with ZipFile(path) as archive:
                artifacts[name] = dict(bytes=path.stat().st_size, sha256=digest,
                                       files=archive.namelist(),
                                       core_sha256=hashlib.sha256(archive.read('axiom_core.py')).hexdigest())
        arms = ['direct', *NAMES]
        for arm in arms:
            trial(directory, arm)
        rows = [{a: trial(directory, a) for a in rng.sample(arms, len(arms))} for _ in range(12)]
    print(json.dumps(dict(protocol='composition-1', seed=42, python=platform.python_version(),
                          arch=platform.machine(), kernel=platform.release(), artifacts=artifacts,
                          blocks_ns=rows, median_ms=summarize(rows)), indent=2))


if __name__ == '__main__':
    main()
