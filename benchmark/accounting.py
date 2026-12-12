"""Measure where CPU time is charged during synchronous local work on Linux."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import resource
import statistics
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'kernel' / 'test_policy.c'
ARMS = ('inline', 'forked', 'build_test')


def cpu_us(who):
    usage = resource.getrusage(who)
    return round((usage.ru_utime + usage.ru_stime) * 1_000_000)


def digest():
    payload = b'axiom' * 1000
    h = hashlib.sha256()
    for _ in range(10000):
        h.update(payload)
    return h.digest()


def fork_digest(expected):
    pid = os.fork()
    if not pid:
        try:
            ok = digest() == expected
        except BaseException:
            os._exit(2)
        os._exit(0 if ok else 1)
    _, status = os.waitpid(pid, 0)
    if status != 0:
        raise RuntimeError(f'digest child failed, wait status {status}')


def build_test(target):
    subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror',
                    str(SOURCE), '-o', str(target)], check=True, timeout=30)
    out = subprocess.check_output([str(target)], text=True, timeout=10)
    if out.strip() != '5 policy assertions passed (native C, not BPF)':
        raise RuntimeError('unexpected policy test output')


def measure(action):
    start = time.monotonic_ns()
    child = cpu_us(resource.RUSAGE_CHILDREN)
    own = cpu_us(resource.RUSAGE_SELF)
    action()
    own = cpu_us(resource.RUSAGE_SELF) - own
    child = cpu_us(resource.RUSAGE_CHILDREN) - child
    wall = time.monotonic_ns() - start
    if own < 0 or child < 0 or own + child == 0:
        raise RuntimeError('invalid CPU accounting interval')
    return dict(self_us=own, waited_us=child, elapsed_ns=wall)


def summarize(blocks):
    result = {}
    for arm in ARMS:
        rows = [block[arm] for block in blocks]
        shares = [100 * r['waited_us'] / (r['self_us'] + r['waited_us']) for r in rows]
        result[arm] = {
            'median_self_us': statistics.median(r['self_us'] for r in rows),
            'median_waited_us': statistics.median(r['waited_us'] for r in rows),
            'median_waited_pct': round(statistics.median(shares), 3),
            'min_waited_pct': round(min(shares), 3),
            'max_waited_pct': round(max(shares), 3),
        }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--blocks', type=int, default=24)
    parser.add_argument('--seed', type=int, default=42)
    args = parser.parse_args()
    if args.blocks < 1:
        parser.error('need at least one block')
    rng = random.Random(args.seed)
    expected = digest()

    def inline():
        if digest() != expected:
            raise RuntimeError('digest mismatch')

    blocks = []
    with tempfile.TemporaryDirectory() as directory:
        actions = {'inline': inline, 'forked': lambda: fork_digest(expected),
                   'build_test': lambda: build_test(Path(directory) / 'test_policy')}
        for action in actions.values():
            measure(action)
        for _ in range(args.blocks):
            blocks.append({arm: measure(actions[arm]) for arm in rng.sample(ARMS, len(ARMS))})
    print(json.dumps(dict(protocol='accounting-1', seed=args.seed,
                          arch=platform.machine(), kernel=platform.release(),
                          python=platform.python_version(),
                          compiler=subprocess.check_output(
                              ['cc', '--version'], text=True).splitlines()[0],
                          inputs={f.name: hashlib.sha256(f.read_bytes()).hexdigest()
                                  for f in (SOURCE, SOURCE.with_name('policy.h'))},
                          blocks=blocks, summary=summarize(blocks)), indent=2))


if __name__ == '__main__':
    main()
