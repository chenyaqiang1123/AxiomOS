"""Exploratory replay with incremental disclosure and no modeled network time."""
from collections import Counter
import json
from statistics import fmean

from benchmark.range_hints import CAP, FIELDS, q, quantize, require
from benchmark.range_results import evaluate, load

BOUNDS = {384: (1, 512), 1280: (513, 1536), 2560: (1537, q.ROWS-1)}


def refine(bounds, pending, slots, queue, ask):
    """Return a safe count for this observation, refining only ambiguous decisions."""
    def capacity(total):
        return max(0, min(queue, (slots-total)//q.ROWS))

    while True:
        low = sum(bounds[i][0] for i in pending)
        high = sum(bounds[i][1] for i in pending)
        if capacity(low) == capacity(high):
            return capacity(low)
        i = max(pending, key=lambda j: (bounds[j][1]-bounds[j][0], -j))
        value = ask(i)
        require(bounds[i][0] <= value <= bounds[i][1], 'answer outside assigned class')
        bounds[i] = (value, value)


def trace(row, coded=True):
    require(row['arm'] == 'exact', 'need exact reference')
    sizes = row['sizes']
    bounds = ([BOUNDS[quantize(n, 'ternary')] for n in sizes] if coded
              else [(1, q.ROWS-1)]*q.N)
    asked = []

    def ask(i):
        require(i not in asked, 'repeated request')
        asked.append(i)
        return sizes[i]

    pending, active, queued, index = set(row['order']), 0, 0, 0
    for _, phase, i in sorted((s[k], k, i) for i, s in enumerate(row['scans']) for k in (3, 7)):
        if phase == 3:
            pending.remove(i)
            queued += 1
        else:
            active -= 1
        if not queued:
            continue
        who, current, _, observed = row['decisions'][index]
        index += 1
        slots = (CAP*q.MIB-current)//4096 - active*q.ROWS
        n = refine(bounds, pending, slots, queued, ask) if pending else queued
        require(who == i and observed == n, 'different action')
        queued -= n
        active += n
    require(index == len(row['decisions']) and not (active or pending or queued), 'incomplete')
    return len(asked)


def audit(arch):
    raw = load(arch, True)
    evaluate(raw, True)
    rows = [dict(zip(FIELDS, r)) for r in raw['rows'] if r[1] == 'exact']
    counts = [trace(row) for row in rows]
    uncoded = [trace(row, False) for row in rows]
    return dict(blocks=len(counts), all_reports=q.N*len(counts), requests=sum(counts),
                uncoded=sum(uncoded), per_block=fmean(counts),
                distribution=dict(sorted(Counter(counts).items())))


if __name__ == '__main__':
    for arch in ('x86_64', 'aarch64'):
        print(arch, json.dumps(audit(arch)))
