"""Same task, two admissible link modes, direct versus resolve versus replay."""
import json
import os
from pathlib import Path
import platform
import random
import statistics
import tempfile
import time

from deploy import delivery as d

ARMS = ('direct', 'resolve', 'replay')


def direct(provider):
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory)
        for name in d.INPUTS:
            (path / name).write_bytes((d.ROOT / 'kernel' / name).read_bytes())
        d.invoke([provider['compiler'], *provider['flags'], d.INPUTS[0], '-o', 'test_policy'], path)
        artifact = d.digest((path / 'test_policy').read_bytes())
        if d.invoke(['./test_policy'], path) != d.EXPECTED:
            raise RuntimeError('direct acceptance mismatch')
        return artifact


def summarize(rows):
    return dict(median_ms={arm: round(statistics.median(b[arm]['ns'] for b in rows)/1e6, 3)
                           for arm in ARMS},
                paired_delta_ms={arm: round(statistics.median(
                    b[arm]['ns'] - b['direct']['ns'] for b in rows)/1e6, 3) for arm in ARMS[1:]})


def run(spec, mode, blocks):
    lock = d.resolve(spec, allow=mode)['lock']
    if lock['provider']['linkage'] != mode:
        raise RuntimeError('incorrect mode')

    def trial(arm):
        start = time.monotonic_ns()
        if arm == 'direct':
            digest = direct(lock['provider'])
        else:
            record = d.resolve(spec, lock if arm == 'replay' else None, allow=mode)
            digest = record['lock']['artifact']['sha256']
        elapsed = time.monotonic_ns() - start
        if digest != lock['artifact']['sha256']:
            raise RuntimeError('different artifact within mode')
        return dict(ns=elapsed, sha256=digest)

    for arm in ARMS:
        trial(arm)
    rng = random.Random(42)
    rows = [{arm: trial(arm) for arm in rng.sample(ARMS, len(ARMS))} for _ in range(blocks)]
    return dict(lock=lock, blocks=rows, summary=summarize(rows))


def main():
    if os.geteuid() == 0:
        raise SystemExit('use an unprivileged account')
    spec = d.read(d.DEFAULT)
    results = {mode: run(spec, mode, 16) for mode in ('dynamic', 'static')}
    print(json.dumps(dict(protocol='delivery-1', seed=42, contract=spec, arch=platform.machine(),
                          kernel=platform.release(), python=platform.python_version(),
                          results=results), indent=2))


if __name__ == '__main__':
    main()
