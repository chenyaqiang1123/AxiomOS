"""Post-review sensitivity. Apply only paired, archived label changes."""
from hashlib import sha256
import json
from . import agent_intent as stats
from .agent_trace import FAMILIES, RUNS


def corrected(rows, changes):
    by_task = {task: list(seq) for task, _, seq, _ in rows}
    seen = set()
    for task, edits in changes:
        if task in seen or task not in by_task or not edits:
            raise ValueError('unpaired task')
        seen.add(task)
        last = -1
        for i, old, new in edits:
            labels = by_task[task]
            if (type(i) != int or not last < i < len(labels) or labels[i] != old
                    or new not in stats.LABELS or old == new):
                raise ValueError('unpaired turn')
            labels[i] = new
            last = i
    return [[task, digest, ''.join(by_task[task]), counts]
            for task, digest, _, counts in rows]


def windows(seq):
    """Count positive decision windows, their first targets and all covered targets."""
    previous = None
    first, covered = set(), set()
    decisions = positives = 0
    for i, label in enumerate(seq):
        if label in FAMILIES:
            previous = label
        elif label in 'EIO' and previous:
            decisions += 1
            hits = [j for j in range(i+1, min(i+4, len(seq))) if seq[j] == previous]
            if hits:
                positives += 1
                first.add(hits[0])
                covered.update(hits)
    return decisions, positives, len(first), len(covered)


def score(rows):
    totals = list(map(sum, zip(*(windows(r[2]) for r in rows))))
    result = stats.analyze(rows, len(rows))
    if totals[:2] != [result['all']['decisions'], result['all']['returns']]:
        raise ValueError('window mismatch')
    return dict(windows=totals, passes=result['passes'],
                scores={mode: {k: result[mode][k] for k in
                        ('sessions', 'projects', 'decisions', 'returns', 'joint_minus_history')}
                        for mode in ('all', 'full', 'native')},
                frozen=stats.evaluate(rows, 'frozen')['joint_minus_history'],
                error=stats.evaluate(rows, 'errors')['joint_minus_history'])


def report():
    raw = (stats.ROOT / 'agent-paired-deltas.json').read_bytes()
    changes = json.loads(raw)
    if set(changes) != set(RUNS):
        raise ValueError('missing cohort')
    results = {}
    for name, edits in changes.items():
        base = stats.load_rows(name)
        results[name] = dict(changed_tasks=len(edits), changed_turns=sum(len(x[1]) for x in edits),
                             original=score(base), corrected=score(corrected(base, edits)))
    return dict(delta_digest=sha256(raw).hexdigest(), results=results)


if __name__ == '__main__':
    print(json.dumps(report(), indent=2, sort_keys=True))
