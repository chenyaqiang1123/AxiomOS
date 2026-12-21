"""Offline, leave-one-project-out forecast of tool-family recurrence."""
from collections import Counter, defaultdict
import json
from hashlib import sha256
from pathlib import Path
import random
import re
from statistics import fmean

from benchmark.agent_trace import FAMILIES, ID, RUNS

PRIMARY = ('codex', 'opus')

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


ARCHIVES = {
    'agent-codex-1.jsonl': 'd5df37055acf18ffb51fa15de7448dca9165f2c8827aa5b5c5f479df5e7994e9',
    'agent-codex-2.jsonl': 'ca929949b0af364c9a3f9e8aafa33d8e953d85fe09e1b18248e0168b29f95aac',
    'agent-gemini-1.jsonl': 'a830aa1584bc0b97949434a8759ce4e9cec3cdb3f6c79367793b5642538acf90',
    'agent-gemini-2.jsonl': '26567df23a1c04166a32e987a46c9d87c7851eee8d2bcb0a882177f22f9f5b1e',
    'agent-opus-1.jsonl': 'd704dafd8fb2c1124160e80ae8bcb2fa2e111bc37433c38f34f3ae1505088fdc',
    'agent-opus-2.jsonl': 'a37dcfa326361b27b8f87938b8ef5a8bcf1a46ee647582474f199bb64dbf12e4',
}


def load_rows(name):
    if name not in RUNS:
        raise ValueError('unknown cohort')
    rows = []
    for part in (1, 2):
        path = ROOT / f'agent-{name}-{part}.jsonl'
        raw = path.read_bytes()
        if sha256(raw).hexdigest() != ARCHIVES[path.name]:
            raise ValueError('unbound archive')
        rows.extend(json.loads(line) for line in raw.splitlines())
    validate(rows, 264 if name == 'gemini' else 300)
    return rows


def validate(rows, size=300):
    keys = [row[0] for row in rows]
    if len(keys) != size or keys != sorted(set(keys)):
        raise ValueError('incomplete or duplicate task index')
    for task, digest, labels, counts in rows:
        if not ID.fullmatch(task) or not set(labels) <= LABELS:
            raise ValueError('unexpected task or action')
        if labels and not re.fullmatch('[0-9a-f]{64}', digest):
            raise ValueError('missing source digest')
        if labels and (not isinstance(counts, list) or len(counts) != 4 or
                       any(type(n) is not int or not 0 <= n <= len(labels) for n in counts)):
            raise ValueError('invalid diagnostic counts')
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
    if mode not in ('all', 'full', 'native', 'frozen', 'errors'):
        raise ValueError('unknown subset')
    grouped = defaultdict(list)
    for task, _, seq, _ in rows:
        session = [e for e in events(seq) if (mode != 'full' or e[4] == 3)
                   and (mode != 'native' or e[0][0] == 'C')]
        if session:
            grouped[task.rsplit('-', 1)[0]].append(session)

    scores = {}
    if len(grouped) < 2:
        raise ValueError('need two projects to hold one out')
    evaluated = []
    for held, sessions in grouped.items():
        train = fit(s for p, tasks in grouped.items() if p != held for s in tasks)
        per_session = []
        for session in sessions:
            if mode == 'frozen':
                session = [e for e in session if e[4] == 3]
                if not session:
                    continue
            evaluated.append(session)
            losses = []
            for h, a, lag, y, _ in session:
                probs = predict(train, h, a, lag)
                losses.append([(p - y)**2 for p in probs] +
                              [float((p >= .5) != y) for p in probs])
                if mode == 'errors':
                    losses[-1].extend([float(y), float(probs[0] >= .5 and not y),
                                       float(probs[2] >= .5 and not y)])
            per_session.append([fmean(c) for c in zip(*losses)])
        if per_session:
            scores[held] = [fmean(c) for c in zip(*per_session)]
    if not scores:
        raise ValueError("no test samples")
    avg = [fmean(c) for c in zip(*scores.values())]
    if mode == 'errors':
        return dict(always_absent=avg[8], history_fp=avg[9], joint_fp=avg[10],
                    history_fn=avg[4] - avg[9], joint_fn=avg[6] - avg[10],
                    joint_minus_history=bootstrap([v[6] - v[4] for v in scores.values()]))
    diffs = [v[2] - v[0] for v in scores.values()]
    return dict(projects=len(scores), sessions=len(evaluated),
                decisions=sum(map(len, evaluated)),
                returns=sum(e[3] for s in evaluated for e in s),
                brier=dict(zip(ARMS, avg[:4])), error=dict(zip(ARMS, avg[4:])),
                joint_minus_history=bootstrap(diffs),
                improved_projects=sum(d < 0 for d in diffs),
                by_project={k: v[2] - v[0] for k, v in scores.items()})


def analyze(rows, size=300):
    validate(rows, size)
    valid = [s for _, _, s, _ in rows if s]
    main = evaluate(rows)
    return dict(indexed=len(rows), valid=len(valid), turns=sum(map(len, valid)),
                no_family=sum(not set(s).intersection(FAMILIES) for s in valid),
                no_decision=len(valid) - main['sessions'],
                all=main, full=evaluate(rows, 'full'), native=evaluate(rows, 'native'),
                passes=(len(valid) >= .9 * len(rows) and main['projects'] >= 10
                        and main['joint_minus_history'][2] < 0
                        and main['brier']['joint'] < main['brier']['lag']))


def study():
    data = {name: load_rows(name) for name in PRIMARY}
    if len({tuple(x[0] for x in rows) for rows in data.values()}) != 1:
        raise ValueError('different task indices')
    result = {name: analyze(rows) for name, rows in data.items()}
    result['advance'] = all(r['passes'] for r in result.values())
    return result


def extension():
    result = {}
    for name in RUNS:
        rows = load_rows(name)
        valid = [r for r in rows if r[2]]
        counts = [r[3] for r in valid]
        audit = dict(zip(('multiple', 'mention', 'wrapper', 'python'),
                         [sum(col) for col in zip(*counts)]))
        audit['mention_sessions'] = sum(bool(c[1]) for c in counts)
        audit['single_family_turns'] = sum(c in FAMILIES for r in valid for c in r[2])
        result[name] = dict(audit=audit, frozen=evaluate(rows, 'frozen'),
                            errors=evaluate(rows, 'errors'))
        if name == 'gemini':
            result[name]['replication'] = analyze(rows, 264)
    return result


if __name__ == '__main__':
    import sys
    print(json.dumps(extension() if '--extension' in sys.argv else study(), indent=2))
