"""Validate trace aggregates. Rounded percentages are for display only."""
import json
from pathlib import Path

from benchmark.prefix_integrity import archive, check_binding
from benchmark.prefix_replay import BLOCK, CAPS, DELAYS, FILES, PIN, check

ROOT = Path(__file__).parent
PRIMARY = (4096, 1000)


def validate_counts(row, cap, reverse, info, longest):
    check(isinstance(row, list) and len(row) == 4 and
          all(type(x) is int for x in row), 'invalid totals')
    hits, useful, upper, broken = row
    # One path can occur at most once per request. Tail-to-root refresh
    # keeps all ancestors of each resident descendant in this LRU model.
    check(0 <= useful <= hits <= upper <= info['blocks'] - info['paths'] and
          hits <= cap * info['requests'] and (not reverse or hits == useful) and
          0 <= broken <= min(hits-useful, info['requests']) and
          bool(broken) == (hits > useful), 'invalid totals')
    # Each fragmented request has a missing published ancestor. Each can
    # contribute at most a cacheful of orphan hits and must miss one slot.
    check(broken <= upper - hits, 'missing published ancestor')
    check(hits - useful <= broken * min(cap, longest - 1), 'too many orphan hits')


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
    calendar = check_binding(trace, archive('prefix-calendar.json'))
    expected = [(c, d, r) for c in CAPS for d in DELAYS for r in (False, True)]
    check(all(isinstance(r, list) and len(r) == 7 for r in trace['rows']) and
          [tuple(row[:3]) for row in trace['rows']] == expected, 'incomplete sweep')
    rows, ceilings, previous, baseline = {}, {}, {}, {}
    for cap, delay, reverse, hits, useful, upper, broken in trace['rows']:
        check(type(reverse) is bool and type(cap) is int and type(delay) is int,
              'invalid schedule')
        validate_counts([hits, useful, upper, broken], cap, reverse, info, calendar['longest'])
        check(ceilings.setdefault(delay, upper) == upper, 'inconsistent ceiling')
        # With the same publication stream there is a single LRU stack.
        # No monotonicity assumption across delays or across write orders.
        h0, u0 = previous.get((delay, reverse), (0, 0))
        check(hits >= h0 and useful >= u0, 'capacity regression')
        previous[delay, reverse] = hits, useful
        key = f'{cap}/{delay}'
        row = rows.setdefault(key, {})
        pct = lambda blocks: round(100*BLOCK*blocks/info['tokens'], 6)
        if not reverse:
            baseline[cap, delay] = useful
            row.update(upper_pct=pct(upper), resident_pct=pct(hits),
                       usable_pct=pct(useful), fragmented=broken)
        else:
            row.update(reverse_pct=pct(useful), reverse_fragmented=broken,
                       gain_pp=pct(useful-baseline[cap, delay]))
    check(all(ceilings[a] >= ceilings[b] for a, b in zip(DELAYS, DELAYS[1:])),
          'increasing publication ceiling')
    check(ceilings[0] == info['blocks'] - info['paths'] - calendar['first_ties'],
          'simultaneous first appearances')
    check(all(ceilings[d] == calendar['upper'][str(d)] for d in DELAYS),
          'publication time mismatch')
    gains = [r['gain_pp'] for r in rows.values()]
    return dict(sweep=rows, min_gain=min(gains), max_gain=max(gains))


def gate(deltas, tokens):
    """Apply the original ±1 percentage point limits without rounding."""
    check(type(tokens) is int and tokens > 0 and
          set(deltas) == {(c, d) for c in CAPS for d in DELAYS} and
          all(type(x) is int for x in deltas.values()), 'invalid gate inputs')
    return (100 * BLOCK * deltas[PRIMARY] >= tokens and
            all(100 * BLOCK * delta >= -tokens for delta in deltas.values()))


def report(data):
    check([t['name'] for t in data] == list(FILES), 'missing or duplicate trace')
    results = {t['name']: summarize(t) for t in data}
    passed = True
    for trace in data:
        if trace['name'] in ('toolagent', 'conversation'):
            u = {(c, d, rev): useful for c, d, rev, _, useful, _, _ in trace['rows']}
            deltas = {(c, d): u[c, d, True] - u[c, d, False] for c in CAPS for d in DELAYS}
            passed &= gate(deltas, trace['info']['tokens'])
    return dict(traces=results, passes=passed)


if __name__ == '__main__':
    print(json.dumps(report(archive('prefix-samples.json')['data']), indent=2))
