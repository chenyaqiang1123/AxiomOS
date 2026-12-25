"""Post-review checks against immutable historical records. No upstream checkout."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from statistics import fmean
import tempfile

from .build_density import FLAGS, compile_one, digest, execute, preprocess, require
from .build_history import History
from .key_audit import candidate, normalized
from .key_results import ENDS, ROOT, UNITS, WARM, load, report
from .key_tradeoff import decompose


def guarded(unit, compiler, strict, raw, flags=FLAGS):
    # Deliberately conservative, including prefixed raw strings. This is a
    # separate control, never substituted into either historical measurement.
    return strict if b'R"' in raw else candidate(unit, compiler, strict, raw, flags)


def probe():
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp)
        cc = execute(p, 'cc', '--version').decode().splitlines()[0]
        rows = []
        for n in (11, 42):
            text = f'const char *v = R"tag(\n# {n} "fixture.c"\n)tag";\n'
            (p/'fixture.c').write_text(text)
            key, raw = preprocess(p, 'fixture', cc)
            obj = p/'fixture.o'
            compile_one(p, 'fixture', obj, raw)
            rows.append([key, digest(normalized(raw)), candidate('fixture', cc, key, raw),
                         guarded('fixture', cc, key, raw), digest(obj.read_bytes())])
        return dict(compiler=cc, fields=['strict', 'normalized', 'candidate', 'guarded', 'object'],
                    equal=[a == b for a, b in zip(*rows)], records=rows)


def bind(left, right):
    for field in ('arch', 'window', 'compiler', 'budget', 'probes'):
        require(left['meta'][field] == right['meta'][field], 'metadata drift')
    require(left['objects'] == right['objects'], 'object identity drift')
    require(left['revs'] == right['revs'], 'revision or reference library drift')


def ledger(data, follow):
    """Independently classify each scored pair before aggregation, in integer us."""
    arm = 'memo' if follow else 'candidate'
    by_pair = {(b, i, a): (elapsed, samples)
               for b, a, i, elapsed, samples, *_ in data['rows']}
    group = []
    proof = sha256()
    for b in range(3 if follow else 4):
        costs = Counter()
        for i, (rev, _, _) in enumerate(data['revs']):
            if i < WARM:
                continue
            baseline, old = by_pair[b, i, 'strict']
            trial, new = by_pair[b, i, arm]
            costs['total'] += trial - baseline
            costs['other'] += (trial - sum(x[0] for x in new)) - (baseline - sum(x[0] for x in old))
            for j, unit in enumerate(UNITS):
                a, z = old[j][0], new[j][0]
                label = {(True, True): 'both_miss', (False, True): 'lost',
                         (True, False): 'gained', (False, False): 'both_hit'}[a > 0, z > 0]
                proof.update(json.dumps([b, rev, unit, label, a, z]).encode()+b'\n')
                if label != 'both_hit':
                    costs[label] += z-a
                if label in ('lost', 'gained'):
                    costs[label+'_hits'] += 1
                    costs[label+'_'+unit] += 1
        group.append(costs)
    fields = ('total', 'both_miss', 'lost', 'gained', 'other')
    out = {f+'_ms': round(fmean(row[f] for row in group)/1000, 4) for f in fields}
    out['events'] = {k: fmean(row[k] for row in group)
                     for k in sorted(set().union(*group)-set(fields))}
    require(out == decompose(data, follow), 'per-category accounting drift')
    return dict(paired_digest=proof.hexdigest(), breakdown=out)


def occupancy(data):
    """Count logical payload at insert before eviction, not RSS."""
    limit = data['meta']['budget']
    over = peak = resident = misses = 0
    for _, arm, i, _, samples, *_ in data['rows']:
        if i == 0:
            cache = History('retire_freq', limit)
        for obj, (us, used) in zip(data['revs'][i][1], samples):
            _, strict, other, size, _ = data['objects'][obj]
            key = strict if arm == 'strict' else other
            hit = cache.lookup(key) is not None
            require(hit == (us == 0), 'unexpected hit')
            if not hit:
                incoming = cache.used + size
                peak = max(peak, incoming)
                over += incoming > limit
                misses += 1
                cache.insert(key, bytes(size), us)
            require(cache.used == used <= limit, 'unexpected retained bytes')
            resident = max(resident, used)
    return dict(limit=limit, retained=resident, before_eviction=peak, over=over, misses=misses)


def review():
    output = {}
    for window in ENDS:
        for arch in ('x86_64', 'aarch64'):
            pair = [load(window, arch, follow) for follow in (False, True)]
            bind(*pair)
            for phase, data in zip(('key', 'memo'), pair):
                follow = phase == 'memo'
                name = f'{phase}-{window}-{arch}'
                result = report(data, follow)
                require(result == json.loads((ROOT/f'{phase}-results-{window}-{arch}.json').read_text()),
                        'historical report drift')
                output[name] = dict(archive=sha256((ROOT/f'{name}.json').read_bytes()).hexdigest(),
                                    objects=len(data['objects']), wrong=result['audit']['wrong'],
                                    capacity=occupancy(data), **ledger(data, follow))
    return output


if __name__ == '__main__':
    import sys
    print(json.dumps(probe() if '--probe' in sys.argv else review(), sort_keys=True, indent=2))
