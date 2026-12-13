"""Resolve and replay one reviewed native test on a trusted Linux host."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

from deploy.build import ROOT, unique_keys

INPUTS = ('test_policy.c', 'policy.h')
DEFAULT = ROOT / 'deploy/contracts/policy.json'
TOOLS = (Path('/usr/bin/cc'), Path('/usr/bin/clang'), Path('/usr/bin/gcc'))
READELF = Path('/usr/bin/readelf')
FLAGS = ['-std=c11', '-Wall', '-Wextra', '-Werror']
MODES = {'dynamic': ['-fPIE', '-pie'], 'static': ['-static']}
EXPECTED = b'5 policy assertions passed (native C, not BPF)\n'
PROBE = b"""#include <stdio.h>
#if !__STDC_HOSTED__ || __STDC_VERSION__ < 201112L
#error A hosted C11 compiler is required
#endif
_Static_assert(sizeof(int) >= 2, "int width");
int main(void) { return puts("ready") < 0; }
"""


class Rejected(ValueError):
    """The requested delivery cannot be admitted."""


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    return json.loads(path.read_text(encoding='utf8'), object_pairs_hook=unique_keys)


def canonical(obj):
    return json.dumps(obj, allow_nan=False, sort_keys=True, separators=(',', ':')).encode()


def validate(spec):
    if not isinstance(spec, dict) or set(spec) != {
            'version', 'task', 'requires', 'linkage', 'max_executable_bytes'}:
        raise Rejected('unexpected contract shape')
    if type(spec['version']) is not int or spec['version'] != 1:
        raise Rejected('unsupported version')
    if spec['task'] != 'native-policy-test':
        raise Rejected('unknown task')
    req = spec['requires']
    if not isinstance(req, list) or len(req) != 2 or not all(
            x in req for x in ('c11-hosted', 'native-elf')):
        raise Rejected('unsupported capability set')
    if spec['linkage'] not in ('dynamic', 'static', 'either'):
        raise Rejected('unsupported linkage')
    n = spec['max_executable_bytes']
    if type(n) is not int or n < 1:
        raise Rejected('positive integer executable size limit required')


def candidates(spec):
    """Operator-defined order. Do not count cc aliases as independent providers."""
    seen = set()
    for entry in TOOLS:
        if not entry.is_file() or not os.access(entry, os.X_OK):
            continue
        resolved = entry.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        for mode in MODES:
            if spec['linkage'] in ('either', mode):
                yield entry, mode


def invoke(argv, cwd):
    return subprocess.run(argv, cwd=cwd, env={'PATH': '/usr/bin:/bin', 'LC_ALL': 'C',
                          'TMPDIR': str(cwd)}, capture_output=True, check=True, timeout=20).stdout


def inspect_elf(binary, mode):
    # Inspect program headers and dynamic tags without running the target.
    info = invoke([READELF, '-W', '-l', '-d', binary], binary.parent)
    interp = any(line.lstrip().startswith(b'INTERP ') for line in info.splitlines())
    needed = b'(NEEDED)' in info
    if (interp, needed) != (mode == 'dynamic', mode == 'dynamic'):
        raise Rejected('ELF linkage mismatch')


def build(cc, mode, source, binary):
    invoke([cc, *FLAGS, *MODES[mode], source, '-o', binary.name], binary.parent)
    inspect_elf(binary, mode)


def prepare(spec, inputs, cc, mode):
    provider = dict(compiler=str(cc), compiler_sha256=digest(cc.read_bytes()),
                    architecture=platform.machine(), linkage=mode,
                    flags=FLAGS + MODES[mode], readelf_sha256=digest(READELF.read_bytes()))
    return dict(format=1, contract_sha256=digest(canonical(spec)),
                sources={k: digest(v) for k, v in inputs.items()}, provider=provider,
                probe_sha256=digest(PROBE), acceptance_sha256=digest(EXPECTED))


def resolve(spec, locked=None, *, root=ROOT, allow='either'):
    validate(spec)
    if allow not in ('either', 'dynamic', 'static'):
        raise Rejected('unknown host policy')
    if allow != 'either' and spec['linkage'] not in ('either', allow):
        raise Rejected('host policy conflicts with required linkage')
    if locked is not None and not isinstance(locked, dict):
        raise Rejected('invalid lock')
    if not READELF.is_file():
        raise Rejected('readelf missing')
    inputs = {name: (root / 'kernel' / name).read_bytes() for name in INPUTS}
    failures = []
    for cc, mode in candidates(spec):
        if allow not in ('either', mode):
            continue
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            plan = prepare(spec, inputs, cc, mode)
            if locked is not None:
                pin = {k: v for k, v in locked.items() if k != 'artifact'}
                if canonical(pin) != canonical(plan):
                    continue
            stage = 'probe'
            try:
                (folder / 'probe.c').write_bytes(PROBE)
                build(cc, mode, 'probe.c', folder / 'probe')
                if invoke(['./probe'], folder) != b'ready\n':
                    raise Rejected('unexpected probe output')
                stage = 'compile'
                for name, data in inputs.items():
                    (folder / name).write_bytes(data)
                binary = folder / 'test_policy'
                build(cc, mode, INPUTS[0], binary)
                payload = binary.read_bytes()
                stage = 'admission'
                plan['artifact'] = dict(bytes=len(payload), sha256=digest(payload))
                if len(payload) > spec['max_executable_bytes']:
                    raise Rejected(f'{len(payload)} bytes exceeds contract limit')
                if locked is not None and canonical(plan) != canonical(locked):
                    raise Rejected('artifact drift')
            except (ValueError, OSError, subprocess.SubprocessError) as exc:
                reason = str(exc) if isinstance(exc, Rejected) else type(exc).__name__
                failures.append(f'{cc.name}/{mode}/{stage}: {reason}')
                continue
            # Never try a second provider after the actual workload has started.
            try:
                output = invoke(['./test_policy'], folder)
            except (OSError, subprocess.SubprocessError) as exc:
                raise RuntimeError('workload failed') from exc
            if output != EXPECTED:
                raise RuntimeError('acceptance check failed')
            return dict(lock=plan, acceptance=output.decode().strip(), skipped=failures)
    raise Rejected('; '.join(failures) or ('lock inputs or provider changed' if locked is not None
                                          else 'no matching compiler'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--contract', type=Path, default=DEFAULT)
    parser.add_argument('--allow-linkage', choices=['either', 'dynamic', 'static'],
                        default='either', help='local lab policy, independent of task requirements')
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--record', type=Path)
    group.add_argument('--replay', type=Path)
    args = parser.parse_args()
    try:
        if os.geteuid() == 0:
            raise Rejected('use an unprivileged account')
        if args.record and args.record.exists():
            raise Rejected('choose a new lock path')
        lock = read(args.replay) if args.replay else None
        if args.replay and not isinstance(lock, dict):
            raise Rejected('invalid lock')
        result = resolve(read(args.contract), lock, allow=args.allow_linkage)
        if args.record:
            with args.record.open('x', encoding='utf8') as stream:
                json.dump(result['lock'], stream, sort_keys=True, indent=2)
                stream.write('\n')
        print(json.dumps(result, indent=2))
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 78
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
