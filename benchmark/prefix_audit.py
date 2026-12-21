"""Post-review diagnostics on the original public trace objects only."""
from collections import Counter
from itertools import groupby
import json
from pathlib import Path
import random
import sys

from .prefix_integrity import archive, same_tree
from .prefix_replay import FILES, PIN, check, encode, read_trace, simulate


def reordered(requests, mode):
    rng = random.Random(1901)
    for _, group in groupby(requests, key=lambda r: r[0]):
        rows = list(group)
        if mode == 'reverse':
            rows.reverse()
        elif mode == 'shuffle':
            rng.shuffle(rows)
        else:
            raise ValueError('order')
        yield from rows


def keys(lines, omit_time=False):
    result = []
    for line in lines:
        obj = json.loads(line)
        if omit_time:
            del obj['timestamp']
        result.append(json.dumps(obj, sort_keys=True, separators=(',', ':')))
    return result


def overlap(left, right):
    a, b = Counter(left), Counter(right)
    common = a & b
    return dict(distinct=len(common), paired=sum(common.values()),
                conversation=sum(a[k] for k in common), toolagent=sum(b[k] for k in common))


def primary(requests):
    return [simulate(requests, 4096, 1000, reverse) for reverse in (False, True)]


def collect(folder):
    lines = {n: read_trace(folder, n) for n in FILES}
    a, b = lines['conversation'], lines['toolagent']
    exact = [keys(a), keys(b)]
    shared = set(exact[0]) & set(exact[1])
    out = dict(pin=PIN, raw=overlap(a, b), exact=overlap(*exact),
               without_time=overlap(keys(a, True), keys(b, True)), traces={})
    samples = archive('prefix-samples.json')
    for name, raw in lines.items():
        requests, info = encode(raw)
        original = next(x for x in samples['data'] if x['name'] == name)
        check(info == original['info'], 'archive metadata drift')
        times = Counter(row[0] for row in requests)
        ties = [v for v in times.values() if v > 1]
        case = dict(tied_groups=len(ties), tied_rows=sum(ties),
                    max_group=max(times.values()))
        for mode in ('reverse', 'shuffle'):
            case[mode] = primary(list(reordered(requests, mode)))
        if name != 'synthetic' and shared:
            # Remove every row whose full record also occurs in the other file.
            subset = [line for line, key in zip(raw, keys(raw)) if key not in shared]
            kept, summary = encode(subset)
            case['exclusive'] = dict(info=summary, rows=primary(kept))
        out['traces'][name] = case
    return out


def verify_audit(folder):
    actual = collect(folder)
    same_tree(archive('prefix-audit.json'), actual, 'audit')
    return actual


if __name__ == '__main__':
    actual = verify_audit(Path(sys.argv[1]))
    print('PREFIX_AUDIT', json.dumps(actual, separators=(',', ':')))
