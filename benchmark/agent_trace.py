"""Reduce public mini-SWE-agent JSON to action classes. Never execute trace text."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import re
import sys
import time
from urllib.request import urlopen
from xml.etree import ElementTree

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
        if message['role'] != 'assistant':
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
    prefix = folder + 'trajs/'
    root = ElementTree.fromstring(read(BUCKET + '?list-type=2&prefix=' + prefix))
    keys = [el.text for el in root.findall('.//{*}Key')]
    found = {}
    for key in keys:
        if not key.startswith(prefix) or not re.fullmatch(r'[\w./-]+', key) or '..' in key:
            continue
        name = key.split('/')[-1].split('.traj')[0].removesuffix('.json')
        if name in ids and key.endswith('.json'):
            if name in found:
                raise ValueError('duplicate trace')
            found[name] = key
    print('Index', len(ids), 'objects', len(keys), 'matched', len(found), flush=True)
    if not found:
        raise ValueError('unknown archive layout')
    return [(i, found.get(i)) for i in ids]


def collect(item):
    name, key = item
    if not key:
        return [name, 'missing', '']
    try:
        raw = read(BUCKET + key)
        return [name, sha256(raw).hexdigest(), reduce_trace(json.loads(raw))]
    except Exception as error:
        return [name, type(error).__name__, '']


if __name__ == '__main__':
    items = manifest(RUNS[sys.argv[1]])
    with ThreadPoolExecutor(max_workers=6) as pool:
        for row in pool.map(collect, items):
            print('LABELS', json.dumps(row, separators=(',', ':')), flush=True)
