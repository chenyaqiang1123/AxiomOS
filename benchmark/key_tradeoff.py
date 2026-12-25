"""Post hoc, paired elapsed-time accounting. No extrapolation to unseen hits."""
from collections import Counter
from statistics import fmean
import json

from benchmark.key_results import ENDS, UNITS, WARM, load, replay


def decompose(data, follow=False):
    replay(data, follow)
    left = 'memo' if follow else 'candidate'
    strict = {(b,i): (us, samples) for b,arm,i,us,samples,*_ in data['rows'] if arm == 'strict'}
    blocks = [Counter() for _ in range(3 if follow else 4)]
    for b, arm, i, elapsed, samples, *_ in data['rows']:
        if arm != left or i < WARM:
            continue
        base, control = strict[b,i]
        counts = blocks[b]
        counts['total'] += elapsed-base
        other = elapsed-base
        for unit, (now,_), (was,_) in zip(UNITS, samples, control):
            other -= now-was
            if now and was:
                counts['both_miss'] += now-was
            elif now:
                counts['lost'] += now
                counts['lost_hits'] += 1
                counts['lost_'+unit] += 1
            elif was:
                counts['gained'] -= was
                counts['gained_hits'] += 1
                counts['gained_'+unit] += 1
        counts['other'] += other
    fields = ('total', 'both_miss', 'lost', 'gained', 'other')
    result = {f+'_ms': round(fmean(b[f] for b in blocks)/1000, 4) for f in fields}
    result['events'] = {k: fmean(b[k] for b in blocks)
                        for k in sorted(set().union(*blocks)-set(fields))}
    return result


if __name__ == '__main__':
    for window in ENDS:
        for arch in ('x86_64', 'aarch64'):
            for follow in (False, True):
                print(window, arch, 'memo' if follow else 'key',
                      json.dumps(decompose(load(window, arch, follow), follow)))
