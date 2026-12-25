"""Post-hoc invalid suffixes under a retained, valid prefix."""
from collections import Counter
from contextlib import ExitStack
from dataclasses import replace
import json
from pathlib import Path

from . import prefix_resume as p


def original_routes():
    path = Path(__file__).with_name('prefix-resume-results.jsonl')
    counts = Counter()
    for line in path.read_bytes().splitlines():
        r = json.loads(line)
        if r['method'] == 'guarded':
            kind = 'outside' if r['event'] == p.OUTSIDE else 'valid' if r['valid'] else 'invalid'
            counts[kind + ('_full' if r['fallback'] else '_skip')] += 1
    return dict(counts)


def suffix_case(n, cut, change):
    base = p.Request(tuple(range(4*n + 2)))
    tokens = list(base.tokens)
    if change == 'filled':
        tokens.extend((8888, 8889))
    else:
        offset = {'first_suffix': 4*cut, 'last_complete': 4*n-1}[change]
        tokens[offset] = -1
    resumed = replace(base, tokens=tuple(tokens))
    pool = {}
    initial = p.chain(pool, base.blocks())
    with ExitStack() as stack:
        db = p.Directory(stack, initial)
        if not p.observed_valid(db, base, initial, base):
            raise RuntimeError('invalid starting state')
        receipt = p.Receipt(cut, initial[cut-1], db.generations())
        truth = p.observed_valid(db, base, initial, resumed)
        blocks = list(resumed.blocks())
        current = p.chain(pool, blocks)
        outcomes = {m: p.decision(db, m, receipt, cut, current, blocks, pool)
                    for m in ('full', 'guarded')}
        return dict(n=n, cut=cut, change=change, valid=truth, **outcomes)


def review():
    rows = [suffix_case(n, cut, change) for n in p.LENGTHS for cut in (n//2, n-4)
            for change in ('first_suffix', 'last_complete', 'filled')]
    return dict(routes=original_routes(), posthoc=rows)


if __name__ == '__main__':
    print(json.dumps(review(), sort_keys=True, indent=2))
