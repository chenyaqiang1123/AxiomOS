"""Offline, leave-one-project-out forecast of tool-family recurrence."""
from collections import Counter, defaultdict
import json
from pathlib import Path
import random
import re
from statistics import fmean

from benchmark.agent_trace import FAMILIES, ID, RUNS

ARMS = ('history', 'action', 'joint', 'lag')
ROOT = Path(__file__).resolve().parent
LABELS = set(FAMILIES + 'XIEOS')


def events(seq):
    last, lag = None, '?'
    counts = Counter()
    for i, action in enumerate(seq):
        if action in FAMILIES:
            last, at = action, i
            counts[last] += 1
        elif action in 'EIO' and last is not None:
            gap = i - at
            prior = seq[i-1] if seq[i-1] in 'EIO' else '-'
            history = (last, 1 if gap == 1 else 2 if gap <= 3 else 4,
                       min(2, counts[last]), prior)
            future = seq[i+1:i+4]
            yield history, action, lag, int(last in future), len(future)
            lag = action


def load_rows(name):
    rows = []
    for part in (1, 2):
        path = ROOT / f'agent-{name}-{part}.jsonl'
        rows.extend(json.loads(line) for line in path.read_text().splitlines())
    validate(rows)
    return rows


def validate(rows):
    keys = [row[0] for row in rows]
    if len(keys) != 300 or keys != sorted(set(keys)):
        raise ValueError('incomplete or duplicate task index')
    for task, digest, labels in rows:
        if not ID.fullmatch(task) or not set(labels) <= LABELS:
            raise ValueError('unexpected task or action')
        if labels and not re.fullmatch('[0-9a-f]{64}', digest):
            raise ValueError('missing source digest')
        if not labels and digest not in ('HTTPError', 'TimeoutError', 'KeyError',
                                        'ValueError', 'JSONDecodeError', 'URLError'):
            raise ValueError('unexplained missing record')


def features(h, a, lag):
    return ((), ('h', h), ('a', a), ('ha', h, a), ('lag', h, lag))


def fit(sessions):
    n, y = Counter(), Counter()
    for session in sessions:
        for h, a, lag, result, _ in session:
            for key in features(h, a, lag):
                n[key] += 1
                y[key] += result
    return n, y


def predict(train, h, a, lag):
    n, y = train
    if not n[()]:
        raise ValueError('no training data')
    base = y[()] / n[()]

    def smooth(k, prior):
        return (y[k] + 12 * prior) / (n[k] + 12)

    _, hk, ak, joint, delay = features(h, a, lag)
    history = smooth(hk, base)
    return history, smooth(ak, base), smooth(joint, history), smooth(delay, history)


def bootstrap(ds):
    rng = random.Random(809)
    draws = sorted(fmean(rng.choices(ds, k=len(ds))) for _ in range(10000))
    return [fmean(ds), draws[249], draws[9749]]


def evaluate(rows, mode='all'):
    if mode not in ('all', 'full', 'native'):
        raise ValueError('unknown subset')
    grouped = defaultdict(list)
    for task, _, seq in rows:
        session = [e for e in events(seq) if (mode != 'full' or e[4] == 3)
                   and (mode != 'native' or e[0][0] == 'C')]
        if session:
            grouped[task.rsplit('-', 1)[0]].append(session)

    scores = {}
    if len(grouped) < 2:
        raise ValueError('need two projects to hold one out')
    for held, sessions in grouped.items():
        train = fit(s for p, tasks in grouped.items() if p != held for s in tasks)
        per_session = []
        for session in sessions:
            losses = []
            for h, a, lag, y, _ in session:
                probs = predict(train, h, a, lag)
                losses.append([(p - y)**2 for p in probs] +
                              [float((p >= .5) != y) for p in probs])
            per_session.append([fmean(c) for c in zip(*losses)])
        scores[held] = [fmean(c) for c in zip(*per_session)]
    avg = [fmean(c) for c in zip(*scores.values())]
    diffs = [v[2] - v[0] for v in scores.values()]
    return dict(projects=len(scores), sessions=sum(map(len, grouped.values())),
                decisions=sum(len(s) for tasks in grouped.values() for s in tasks),
                returns=sum(e[3] for tasks in grouped.values() for s in tasks for e in s),
                brier=dict(zip(ARMS, avg[:4])), error=dict(zip(ARMS, avg[4:])),
                joint_minus_history=bootstrap(diffs),
                improved_projects=sum(d < 0 for d in diffs),
                by_project={k: v[2] - v[0] for k, v in scores.items()})


def analyze(rows):
    validate(rows)
    valid = [s for _, _, s in rows if s]
    main = evaluate(rows)
    return dict(indexed=len(rows), valid=len(valid), turns=sum(map(len, valid)),
                no_family=sum(not set(s).intersection(FAMILIES) for s in valid),
                no_decision=len(valid) - main['sessions'],
                all=main, full=evaluate(rows, 'full'), native=evaluate(rows, 'native'),
                passes=(len(valid) >= .9 * len(rows) and main['projects'] >= 10
                        and main['joint_minus_history'][2] < 0
                        and main['brier']['joint'] < main['brier']['lag']))


def study():
    data = {name: load_rows(name) for name in RUNS}
    if len({tuple(x[0] for x in rows) for rows in data.values()}) != 1:
        raise ValueError('different task indices')
    result = {name: analyze(rows) for name, rows in data.items()}
    result['advance'] = all(r['passes'] for r in result.values())
    return result


if __name__ == '__main__':
    print(json.dumps(study(), indent=2))
