"""Offline bindings for the previously reviewed trace artifacts.

Digests detect local drift from the reviewed bytes, not publisher identity.
The calendar is computed independently of cache admission and replacement.
"""
from hashlib import sha256
import json
from pathlib import Path

from .prefix_replay import DELAYS, FILES, PIN, check

ROOT = Path(__file__).parent
DIGESTS = {
    'prefix-dependence.json': '42abee917a55ad9cd14ab6da7e352ee2838998cb78dc827bec66e8964cde01e8',
    'prefix-calendar.json': 'e005449226c410b1420444c075f0f7d0179af67b0d75205bb2ea01fb7acd47f2',
    'prefix-samples.json': 'da7a731bedb68b9444376847be50e80b549249053c5421c62ce21f751b241338',
    'prefix-results.json': '67f92f06109c2f48133acc886b0c7eeee4d7b55a973cd329c41d4cc4ea74634e',
    'prefix-audit.json': '697d60fb60867cb5220fbff8ab7a3a456d626552123fcbff5a37810c5a77cc82',
}


def archive(name, root=ROOT):
    raw = (root / name).read_bytes()
    check(sha256(raw).hexdigest() == DIGESTS[name], 'archive drift: ' + name)
    return json.loads(raw)


def same_tree(expected, actual, path='root'):
    """Compare every field, sequence length, order and scalar type."""
    check(type(expected) is type(actual), 'type mismatch at ' + path)
    if isinstance(expected, dict):
        check(expected.keys() == actual.keys(), 'fields mismatch at ' + path)
        for key in expected:
            same_tree(expected[key], actual[key], path + '.' + key)
    elif isinstance(expected, list):
        check(len(actual) == len(expected), 'length mismatch at ' + path)
        for i, value in enumerate(expected):
            same_tree(value, actual[i], f'{path}[{i}]')
    else:
        check(expected == actual, 'value mismatch at ' + path)


def calendar(requests):
    """The earliest appearance of a whole path determines its publication."""
    earliest = {}
    same_batch = longest = 0
    upper = {str(d): 0 for d in DELAYS}
    previous = -1
    for stamp, _, path, _ in requests:
        check(stamp >= previous, 'unsorted arrivals')
        previous = stamp
        longest = max(longest, len(path))
        for node in path:
            if node not in earliest:
                earliest[node] = stamp
                continue
            first = earliest[node]
            if stamp == first:
                same_batch += 1
                continue
            for delay in DELAYS:
                upper[str(delay)] += first + delay <= stamp
    return dict(first_ties=same_batch, longest=longest, upper=upper)


def check_binding(trace, limits):
    item = limits['traces'][trace['name']]
    check(limits['pin'] == PIN and item['oid'] == FILES[trace['name']][0],
          'calendar input drift')
    same_tree(item['info'], trace['info'], 'info')
    return item['calendar']
