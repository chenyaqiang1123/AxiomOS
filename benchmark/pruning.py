"""Matched event-only comparison with identical settings and different file sets."""
import json
from pathlib import Path
import random
import statistics
import tempfile
from zipfile import ZipFile, ZipInfo

from benchmark.composition import trial, build, ROOT
from deploy.build import MODULES


def main():
    rng = random.Random(42)
    with tempfile.TemporaryDirectory() as temp:
        base = Path(temp)
        dirs = {key: base / key for key in ('trimmed', 'retained')}
        for folder in dirs.values():
            folder.mkdir()
            build(folder / 'events.pyz', ROOT / 'deploy/profiles/events.json')
        with ZipFile(dirs['retained'] / 'events.pyz', 'a') as out:
            for name in MODULES.values():
                out.writestr(ZipInfo(name), (ROOT / name).read_bytes())
        sizes = {k: (d / 'events.pyz').stat().st_size for k, d in dirs.items()}
        for folder in dirs.values():
            trial(folder, 'events')
        rows = [{k: trial(dirs[k], 'events') for k in rng.sample(list(dirs), 2)}
                for _ in range(24)]
    delta = [r['trimmed']-r['retained'] for r in rows]
    print(json.dumps(dict(protocol='pruning-1', seed=42, bytes=sizes, blocks_ns=rows,
                          trimmed_faster=sum(x < 0 for x in delta),
                          median_paired_delta_ms=statistics.median(delta)/1e6), indent=2))


if __name__ == '__main__':
    main()
