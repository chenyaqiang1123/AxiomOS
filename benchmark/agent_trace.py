"""Reduce public mini-SWE-agent JSON to action classes. Never execute trace text."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import re
import sys
import time
from urllib.request import urlopen
from urllib.error import HTTPError

SOURCE = '40f164d5b8f1d249bf95a6df8b74b577fd8e519d'
RUNS = {'codex': '20260220_mini-v2.0.0_gpt-5-2-codex',
        'opus': '20260213_mini-v2.0.0a0_claude-4-6-opus'}
BUCKET = 'https://swe-bench-submissions.s3.amazonaws.com/'
ID = re.compile(r'[a-zA-Z0-9_.-]+__[a-zA-Z0-9_.-]+-\d+')
# Match a command at a simple shell boundary. Ignore heredoc bodies after line 1
# when the first line opens a heredoc. This is a feature extractor, not a shell.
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


def classify(commands):
    matches = set()
    for command in commands:
        if not isinstance(command, str):
            raise ValueError('missing command')
        line = command.split('\n', 1)[0]
        if 'COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT' in line:
            return 'S'
        text = line if '<<' in line else command
        matches.update(k for k, pat in PATTERNS.items() if pat.search(text))
    if len(matches.intersection(FAMILIES)) > 1:
        return 'X'
    return next((k for k in RULES if k in matches), 'O')


def reduce_trace(data):
    turns = []
    for message in data['messages']:
        # mini v2 chat completions carry a role, Responses records carry output.
        if message.get('role') != 'assistant' and not (
                message.get('role') is None and isinstance(message.get('output'), list)):
            continue
        actions = message.get('extra', {}).get('actions', [])
        if actions:
            turns.append(classify([a['command'] for a in actions]))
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
        except OSError:
            if attempt == 2:
                raise
            time.sleep(1 + attempt)


def manifest(run):
    folder = 'multilingual/' + run + '/'
    url = 'https://raw.githubusercontent.com/SWE-bench/experiments/' + SOURCE
    ids = sorted(json.loads(read(url + '/evaluation/' + folder + 'per_instance_details.json')))
    if len(ids) != 300 or not all(ID.fullmatch(i) for i in ids):
        raise ValueError('unexpected index')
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


def collect(item):
    name, key = item
    try:
        raw = read(key)
        return [name, sha256(raw).hexdigest(), reduce_trace(json.loads(raw))]
    except Exception as error:
        return [name, type(error).__name__, '']


if __name__ == '__main__':
    items = manifest(RUNS[sys.argv[1]])
    with ThreadPoolExecutor(max_workers=6) as pool:
        valid = 0
        for row in pool.map(collect, items):
            valid += bool(row[2])
            print('LABELS', json.dumps(row, separators=(',', ':')), flush=True)
    if valid < 0.9 * len(items):
        raise SystemExit('insufficient trace coverage')
