"""Within-session equality and controlled invalidation scenarios for native turns."""
from collections import Counter
import json

from benchmark.agent_repeat import ROOT, sessions, require

MODELS = ('codex', 'opus', 'gemini')
STATES = ('stable', 'edited')


def load(model):
    reference = list(sessions(model))
    raw = (ROOT/f'native-{model}.jsonl').read_text().splitlines()
    require(len(raw) == len(reference), 'missing session')
    for (name, _, actions), line in zip(reference, raw):
        key, rows = json.loads(line)
        require(key == name and [r[0] for r in rows] == [i for i, a in enumerate(actions)
                                                        if a == 'C'], 'native turn mismatch')
        keys, replies = set(), set()
        for turn, cid, rid, batch in rows:
            require(all(type(v) is int for v in (turn, cid, rid, batch)) and
                    0 <= cid <= len(keys) and -1 <= rid <= len(replies) and batch >= 1
                    and (batch == 1 or rid == -1), 'invalid equality labels')
            keys.add(cid)
            if rid >= 0:
                replies.add(rid)
        yield name, actions, rows


def describe(model):
    counts = Counter()
    for _, actions, rows in load(model):
        counts.update(sessions=1, turns=len(rows), returns=len(rows)-1)
        seen = {rows[0][1]}
        for (t, cmd, reply, _), (u, other, output, _) in zip(rows, rows[1:]):
            equal = cmd == other
            edit = 'E' in actions[t+1:u]
            short = u-t <= 3
            visible = equal and min(reply, output) >= 0
            counts.update(any_prior=other in seen, previous=equal, short=short,
                          short_same=short and equal, edited=edit, edited_same=edit and equal,
                          comparable=visible, equal_reply=visible and reply == output)
            seen.add(other)
    return dict(counts)


def versions(actions, rows, state):
    require(state in STATES, 'bad scenario')
    generation = 0
    prior = -1
    pairs = []
    for t, cmd, _, _ in rows:
        require(actions[t] == 'C' and t > prior, 'wrong order')
        if prior >= 0 and state == 'edited' and 'E' in actions[prior+1:t]:
            generation += 1
        pairs.append((cmd, generation))
        prior = t
    return pairs


if __name__ == '__main__':
    print(json.dumps({m: describe(m) for m in MODELS}, indent=2))
