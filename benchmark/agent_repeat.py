"""Re-read pinned native turns. Never execute trace text or publish command strings."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import sys

# Reproduce the frozen cohort labels, including the historical heredoc rule.
from benchmark import agent_trace_v1 as source

ROOT = Path(__file__).parent


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def sessions(model):
    require(model in source.RUNS, 'unknown cohort')
    for part in (1, 2):
        for line in (ROOT/f'agent-{model}-{part}.jsonl').read_text().splitlines():
            name, digest, actions, _ = json.loads(line)
            if 'C' in actions:
                yield name, digest, actions


def visible(reply):
    # Restrict to the immediate, single action's textual observation.
    if reply.get('role') not in ('tool', 'user') and reply.get('type') != 'function_call_output':
        return None
    value = reply.get('content', reply.get('output'))
    if isinstance(value, list) and len(value) == 1 and isinstance(value[0], dict):
        value = value[0].get('text')
    if isinstance(value, str) and value.strip():
        return value


def reduce_ids(data, expected):
    require(source.reduce_trace(data) == expected, 'label drift')
    commands, results, rows = {}, {}, []
    turn = 0
    messages = data['messages']
    for i, message in enumerate(messages):
        batch = next(source.action_turns({'messages': [message]}), None)
        if not batch:
            continue
        if expected[turn] == 'C':
            key = tuple(batch)
            cid = commands.setdefault(key, len(commands))
            response = visible(messages[i+1]) if len(batch) == 1 and i+1 < len(messages) else None
            rid = -1 if response is None else results.setdefault(response, len(results))
            rows.append([turn, cid, rid, len(batch)])
        turn += 1
    require(turn == len(expected), 'turn mismatch')
    return rows


def collect(model):
    pinned = list(sessions(model))
    urls = dict(source.manifest(source.RUNS[model]))

    def one(item):
        name, digest, actions = item
        raw = source.read(urls[name])
        require(sha256(raw).hexdigest() == digest, 'object drift')
        data = json.loads(raw)
        require(data.get('instance_id', name) == name, 'wrong instance')
        return [name, reduce_ids(data, actions)]

    with ThreadPoolExecutor(max_workers=4) as pool:
        for row in pool.map(one, pinned):
            print('NATIVE_IDS '+json.dumps(row, separators=(',', ':')), flush=True)


if __name__ == '__main__':
    collect(sys.argv[1])
