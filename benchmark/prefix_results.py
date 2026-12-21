"""Validate the aggregate trace archive. Rates use all input tokens as denominator."""
import json
from pathlib import Path

from benchmark.prefix_replay import BLOCK, CAPS, DELAYS, FILES, PIN, check

ROOT = Path(__file__).parent


def summarize(trace):
    name, info = trace['name'], trace['info']
    oid, _, count = FILES[name]
    check(trace['pin'] == PIN and trace['oid'] == oid and info['requests'] == count,
          'wrong trace')
    check(all(type(x) is int and x >= 0 for x in info.values()), 'invalid counts')
    check(info['blocks'] <= count*info['paths'] and
          info['reordered'] <= count and info['fewer_ids'] + info['extra_ids'] <= count and
          info['multiple_parents'] <= info['paths']//2, 'invalid metadata')
    check(0 < info['paths'] <= info['blocks'] and info['blocks']*BLOCK <= info['tokens'],
          'bad denominator')
    expected = [(c,d,r) for c in CAPS for d in DELAYS for r in (False, True)]
    check([tuple(row[:3]) for row in trace['rows']] == expected, 'incomplete sweep')
    rows, ceilings = {}, {}
    for cap, delay, reverse, hits, useful, upper, broken in trace['rows']:
        # Every distinct path must miss on its first occurrence, even at zero delay.
        check(type(reverse) is bool and
              all(type(v) is int for v in (cap, delay, hits, useful, upper, broken)) and
              0 <= useful <= hits <= upper <= info['blocks'] - info['paths'] and
              hits <= cap * count and broken <= info['blocks'] - hits and
              (not reverse or hits == useful) and
              0 <= broken <= min(hits-useful, count) and bool(broken) == (hits > useful),
              'invalid totals')
        check(ceilings.setdefault(delay, upper) == upper, 'inconsistent ceiling')
        key = f'{cap}/{delay}'
        row = rows.setdefault(key, {})
        pct = lambda blocks: round(100*BLOCK*blocks/info['tokens'], 6)
        if not reverse:
            row.update(upper_pct=pct(upper), resident_pct=pct(hits),
                       usable_pct=pct(useful), fragmented=broken)
        else:
            row.update(reverse_pct=pct(useful), reverse_fragmented=broken,
                       gain_pp=pct(useful-trace['rows'][expected.index((cap,delay,False))][4]))
    check(all(ceilings[a] >= ceilings[b] for a, b in zip(DELAYS, DELAYS[1:])),
          'increasing publication ceiling')
    gains = [r['gain_pp'] for r in rows.values()]
    return dict(sweep=rows, min_gain=min(gains), max_gain=max(gains))


def report(data):
    check([t['name'] for t in data] == list(FILES), 'missing or duplicate trace')
    results = {t['name']: summarize(t) for t in data}
    passed = all(results[n]['sweep']['4096/1000']['gain_pp'] >= 1 and
                 results[n]['min_gain'] >= -1 for n in ('toolagent', 'conversation'))
    return dict(traces=results, passes=passed)


if __name__ == '__main__':
    samples = json.loads((ROOT/'prefix-samples.json').read_text())
    print(json.dumps(report(samples['data']), indent=2))
