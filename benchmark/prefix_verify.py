"""Verify immutable summaries locally, or reproduce them against pinned input files."""
import argparse
from collections import defaultdict
import json
from pathlib import Path

from . import prefix_audit, prefix_replay
from .prefix_integrity import archive, calendar, same_tree
from .prefix_replay import FILES, PIN, BLOCK, check
from .prefix_results import report


def dependence(left, right):
    """Descriptive matching, with multiplicity. No call or user identifiers."""
    def groups(records):
        groups_by_key = defaultdict(list)
        for row in records:
            key = (row['timestamp'], row['input_length'], row['output_length'])
            groups_by_key[key].append(tuple(row['hash_ids']))
        return groups_by_key

    a, b = groups(left), groups(right)
    shared = sorted(a.keys() & b.keys())
    ambiguous = [k for k in shared if len(a[k]) != 1 or len(b[k]) != 1]
    # Only count ambiguous groups if pairing order cannot change the mapping.
    check(all(len(set(a[k])) == len(set(b[k])) == 1 for k in ambiguous),
          'ambiguous pairing order')
    pairs = [(k, x, y) for k in shared for x, y in zip(a[k], b[k])]
    result = dict(shared_keys=len(shared), ambiguous_keys=len(ambiguous),
                  matched=len(pairs), left=sum(map(len, a.values())),
                  right=sum(map(len, b.values())))
    for mode in ('provided', 'complete'):
        forward, backward = defaultdict(set), defaultdict(set)
        positions = 0
        for (_, length, _), x, y in pairs:
            check(len(x) == len(y), 'unaligned block counts')
            n = min(length // BLOCK, len(x)) if mode == 'complete' else len(x)
            positions += n
            for p, q in zip(x[:n], y[:n]):
                forward[p].add(q)
                backward[q].add(p)
        result[mode] = dict(positions=positions, source_ids=len(forward),
                            target_ids=len(backward),
                            forward_conflicts=sum(len(v) > 1 for v in forward.values()),
                            backward_conflicts=sum(len(v) > 1 for v in backward.values()))
    return result


def verify(folder=None):
    samples = archive('prefix-samples.json')
    same_tree({'sha': 'eec9f87edc822285228911a9f520b5abd75276b0',
               'run': 50721645522, 'job': 156515035079},
              {k: v for k, v in samples.items() if k != 'data'}, 'sample origin')
    data = samples['data']
    summary = report(data)
    same_tree(archive('prefix-results.json'), summary, 'summary')
    if folder is None:
        archive('prefix-audit.json')
    calendars = archive('prefix-calendar.json')
    dependency = archive('prefix-dependence.json')
    if folder is not None:
        actual = {'pin': PIN, 'traces': {}}
        for entry in data:
            name = entry['name']
            requests, info = prefix_replay.encode(prefix_replay.read_trace(folder, name))
            actual['traces'][name] = dict(oid=FILES[name][0], info=info,
                                          calendar=calendar(requests))
            del requests
            same_tree(entry, prefix_replay.collect(folder, name), 'sweep.' + name)
        same_tree(calendars, actual, 'publication')
        prefix_audit.verify_audit(folder)

        def source(name):
            return map(json.loads, prefix_replay.read_trace(folder, name))

        same_tree(dependency, dependence(source('conversation'), source('toolagent')),
                  'dependence')
    return dict(replayed=folder is not None, historical_gate=summary['passes'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--traces', type=Path,
                        help='Existing local directory of the three pinned JSONL inputs')
    print(json.dumps(verify(parser.parse_args().traces)))
