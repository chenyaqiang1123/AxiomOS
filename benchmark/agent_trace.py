"""Reduce public mini-SWE-agent JSON to action classes. Never execute trace text."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import re
import sys
import time
from urllib.request import urlopen
from urllib.error import HTTPError
from http.client import IncompleteRead

SOURCE = '40f164d5b8f1d249bf95a6df8b74b577fd8e519d'
REPLICA = '20260902_mini-v2.4.6_gemini-3-5-flash'
REVISION = '8dcca98587e7f698753903e3b1747eb5dc013cb1'
RUNS = {'gemini': REPLICA, 'codex': '20260220_mini-v2.0.0_gpt-5-2-codex',
        'opus': '20260213_mini-v2.0.0a0_claude-4-6-opus'}
BUCKET = 'https://swe-bench-submissions.s3.amazonaws.com/'
ID = re.compile(r'[a-zA-Z0-9_.-]+__[a-zA-Z0-9_.-]+-\d+')
# Match a command at a simple shell boundary. This is a feature extractor, not a shell.
START = r'(?:^|[;&|])\s*(?:[\w]+=\S+\s+)*(?:(?:time|env)\s+)?(?:\./)?'
RULES = {
    'C': r'(?:make|gmake|cmake|ninja|ctest|gcc|g\+\+|clang\+?\+?|cc|c\+\+)(?=\s|$)',
    'R': r'cargo\s+(?:\+\S+\s+)?(?:test|build|check|run|nextest)\b',
    'G': r'go\s+(?:test|build|run)\b',
    'J': r'(?:mvnw?|gradlew?|ant|javac)(?=\s|$)',
    'N': r'(?:npm|pnpm|yarn|bun|npx)\s+(?:run\s+)?(?:test\w*|build|jest|vitest|mocha)\b',
    'T': r'(?:bundle\s+exec\s+)?(?:rspec|rake|(?:vendor/bin/)?phpunit|pytest|composer\s+test)\b',
    'E': r'(?:apply_patch|patch|sed\s+-\S*i|(?:cat|tee)\s*>|git\s+(?:apply|restore|checkout))',
    'I': r'(?:cat|head|tail|ls|rg|grep|sed|find|awk|less|git\s+(?:diff|show|status))\b',
}
PATTERNS = {k: re.compile(START + pattern, re.M) for k, pattern in RULES.items()}
FAMILIES = 'CRGJNT'


# A bounded lexical approximation. Skip quoted strings and comments when
# finding word-delimited here-documents. Never evaluate any shell syntax.
LEX = re.compile(r"""\\.|'[^']*'|"(?:\\.|[^"\\])*"|(?<!\S)\#.*|
    (?<!<)<<(?!<)(-?)[ \t]*(?:'([^']+)'|"([^"]+)"|\\?([\w.-]+))""", re.X)


def visible(command):
    lines = iter(command.split('\n'))
    for line in lines:
        yield line
        for match in LEX.finditer(line):
            if match[1] is None:
                continue
            stop = next(x for x in match.groups()[1:] if x is not None)
            for body in lines:
                if (body.lstrip('\t') if match[1] else body) == stop:
                    break
            else:
                return


def classify(commands, *, legacy=False):
    matches = set()
    for command in commands:
        if not isinstance(command, str):
            raise ValueError('missing command')
        line = command.split('\n', 1)[0]
        if 'COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT' in line:
            return 'S'
        if legacy:
            text = line if '<<' in line else command
        else:
            text = '\n'.join(visible(command))
        matches.update(k for k, pat in PATTERNS.items() if pat.search(text))
    if len(matches.intersection(FAMILIES)) > 1:
        return 'X'
    return next((k for k in RULES if k in matches), 'O')


def action_turns(data):
    for message in data['messages']:
        # mini v2 chat completions carry a role, Responses records carry output.
        if message.get('role') != 'assistant' and not (
                message.get('role') is None and isinstance(message.get('output'), list)):
            continue
        actions = message.get('extra', {}).get('actions', [])
        if actions:
            yield [a['command'] for a in actions]


def reduce_trace(data):
    turns = [classify(batch) for batch in action_turns(data)]
    if not turns:
        raise ValueError('no action turns')
    return ''.join(turns)


def read(url):
    for attempt in range(3):
        try:
            with urlopen(url, timeout=20) as src:
                data = src.read(16 * 1024**2 + 1)
            if len(data) > 16 * 1024**2:
                raise ValueError('oversize')
            return data
        except HTTPError as exc:
            if exc.code < 500 or attempt == 2:
                raise
            time.sleep(1 + attempt)
        except (OSError, IncompleteRead):
            if attempt == 2:
                raise
            time.sleep(1 + attempt)


def manifest(run):
    folder = 'multilingual/' + run + '/'
    url = 'https://raw.githubusercontent.com/SWE-bench/experiments/' + SOURCE
    ids = sorted(json.loads(read(url + '/evaluation/' + folder + 'per_instance_details.json')))
    if len(ids) != (264 if run == REPLICA else 300) or not all(ID.fullmatch(i) for i in ids):
        raise ValueError('unexpected index')
    if run == REPLICA:
        prefix = f'https://raw.githubusercontent.com/SWE-bench/{run}/{REVISION}/trajs/'
        # These two basenames repeat the suffix in the pinned public tree.
        stems = {'mrdoob__three.js-25687': 'mrdoob__three.js-25687.js-25687',
                 'mrdoob__three.js-26589': 'mrdoob__three.js-26589.js-26589'}
        return [(i, prefix + stems.get(i, i) + '.traj.json') for i in ids]
    prefix = BUCKET + folder + 'trajs/'
    # Object reads need no bucket listing. Probe one indexed public task.
    for layout in ('{0}/{0}.traj.json', '{0}.traj.json'):
        try:
            read(prefix + layout.format(ids[0]))
        except HTTPError as exc:
            print('public object status', exc.code, flush=True)
            if exc.code in (403, 404):
                continue
            raise
        print('Index', len(ids), 'layout', layout, flush=True)
        return [(i, prefix + layout.format(i)) for i in ids]
    raise ValueError('no public object for index probe')


# Broad textual matches are diagnostics only. They include comments and arguments.
MENTION = re.compile(r'(?<![\w-])(?:' + '|'.join(RULES[k] for k in FAMILIES) + ')', re.M)
WRAPPER = re.compile(r'^\s*(?:(?:/bin/)?(?:bash|sh|zsh)\s+-|sudo\s|timeout\s)')
PYTHON = re.compile(START + r'python[\d.]*\b', re.M)


def audit(data):
    turns = list(action_turns(data))
    return [sum(len(b) > 1 for b in turns)] + [
        sum(any(pat.search(c) for c in b) for b in turns)
        for pat in (MENTION, WRAPPER, PYTHON)]


def collect(item):
    name, key = item
    try:
        raw = read(key)
        data = json.loads(raw)
        if data.get('instance_id', name) != name:
            raise ValueError('different task')
        return [name, sha256(raw).hexdigest(), reduce_trace(data), audit(data)]
    except Exception as error:
        return [name, type(error).__name__, '', None]


def bound_delta(pair):
    (name, url), reference = pair
    try:
        if name != reference[0]:
            raise ValueError('task binding')
        raw = read(url)
        if sha256(raw).hexdigest() != reference[1]:
            raise ValueError('source digest')
        data = json.loads(raw)
        if data.get('instance_id', name) != name:
            raise ValueError('task identity')
        old = ''.join(classify(b, legacy=True) for b in action_turns(data))
        if old != reference[2] or audit(data) != reference[3]:
            raise ValueError('baseline drift')
        new = reduce_trace(data)
        if len(new) != len(old):
            raise ValueError('turn drift')
        return name, [[i, a, b] for i, (a, b) in enumerate(zip(old, new)) if a != b], None
    except (OSError, IncompleteRead, ValueError, KeyError, TypeError, AttributeError) as exc:
        # Do not print raw trace content, exception text, or URLs.
        code = str(exc.code) if isinstance(exc, HTTPError) else type(exc).__name__
        return name, [], code


def recollect(cohort):
    from benchmark.agent_intent import load_rows
    reference = load_rows(cohort)
    items = manifest(RUNS[cohort])
    if [i for i, _ in items] != [r[0] for r in reference]:
        raise ValueError('source task index changed')
    with ThreadPoolExecutor(max_workers=6) as pool:
        records = list(pool.map(bound_delta, zip(items, reference)))
    failures = [(name, err) for name, _, err in records if err]
    if failures:
        for failure in failures:
            print('FAILED_SOURCE', json.dumps(failure), flush=True)
        raise SystemExit('unpaired sources, no sensitivity estimates')
    for name, delta, _ in records:
        if delta:
            print('DELTA', json.dumps([name, delta], separators=(',', ':')), flush=True)
    print('PAIRED', cohort, len(records), flush=True)


if __name__ == '__main__':
    recollect(sys.argv[1])
