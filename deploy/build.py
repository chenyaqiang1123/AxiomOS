"""Compose a deterministic observation-only zipapp from reviewed local modules."""
import argparse
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
DEFAULT = ROOT / 'deploy/profiles/portable.json'
MODULES = {'process': 'axiom_proc.py', 'leader': 'axiom_sched.py'}


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f'duplicate profile key: {key}')
        result[key] = value
    return result


def resolve(profile):
    spec = json.loads(profile.read_text(encoding='utf8'), object_pairs_hook=unique_keys)
    if not isinstance(spec, dict) or set(spec) != {'version', 'required', 'optional'}:
        raise ValueError('expected version, required and optional')
    if type(spec['version']) is not int or spec['version'] != 1:
        raise ValueError('unsupported version')
    selected = set()
    for key in ('required', 'optional'):
        entries = spec[key]
        if not isinstance(entries, list):
            raise ValueError('capabilities must be lists')
        for item in entries:
            if not isinstance(item, str) or item not in MODULES or item in selected:
                raise ValueError(f'unknown or duplicate capability: {item!r}')
            selected.add(item)
        spec[key] = sorted(entries)
    return spec, sorted(MODULES[c] for c in selected)


def build(target, profile=DEFAULT):
    spec, modules = resolve(profile)
    files = {'__main__.py': 'deploy/observe.py', 'axiom_core.py': 'axiom_core.py',
             'LICENSE': 'LICENSE', **{name: name for name in modules}}
    payload = {name: (ROOT / path).read_bytes() for name, path in files.items()}
    payload['selection.py'] = ('PROFILE = ' + repr(dict(sorted(spec.items()))) + '\n').encode()
    with ZipFile(target, 'x') as archive:
        for name, data in sorted(payload.items()):
            archive.writestr(ZipInfo(name), data)
    return hashlib.sha256(target.read_bytes()).hexdigest()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile', type=Path, default=DEFAULT)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    try:
        print(build(args.output, args.profile), ' ', args.output, sep='')
    except (ValueError, OSError) as error:
        parser.error(str(error))
