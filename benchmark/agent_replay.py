"""Execute only a fixed local compilation fixture, never the commands in a trace."""
from contextlib import contextmanager
from hashlib import sha256
from io import BytesIO
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import platform
import random
import re
import select
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
import uuid

from benchmark.native_pairs import MODELS, STATES, ROOT, load, require, versions

SEED = 1515
ARMS = ('ready_build', 'ready_cache', 'pause_build', 'pause_cache')


def schedule():
    rng = random.Random(SEED)
    items = [(m, name, actions, rows) for m in MODELS for name, actions, rows in load(m)]
    rng.shuffle(items)
    # Each arm occupies each position once per four sessions within each scenario.
    offsets = []
    for _ in range(len(items)//4):
        offsets += rng.sample(range(4), 4)
    for k, (model, name, actions, rows) in enumerate(items):
        for state in rng.sample(STATES, 2):
            offset = (offsets[k]+2*STATES.index(state)) % 4
            for step in (0, 1, 3, 2):
                yield model, name, state, ARMS[(step+offset) % 4], versions(actions, rows, state)


API_SEED = 1516
API_ARMS = (*ARMS, 'api_build', 'api_cache')


def api_schedule():
    rng = random.Random(API_SEED)
    items = [(m, name, actions, rows) for m in MODELS for name, actions, rows in load(m)]
    rng.shuffle(items)
    offsets = []
    while len(offsets) < len(items):
        offsets.extend(rng.sample(range(6), 6))
    for offset, (m, name, actions, rows) in zip(offsets, items):
        seq = versions(actions, rows, 'edited')
        for step in (0, 1, 5, 2, 4, 3):
            yield m, name, 'edited', API_ARMS[(step+offset) % 6], seq


def check_key(cmd, revision):
    require(all(type(x) is int and 0 <= x < 65536 for x in (cmd, revision)), 'invalid key')


def clock():
    return time.monotonic_ns()//1000


def output(*args, cwd=None, data=None):
    return subprocess.check_output(args, cwd=cwd, input=data, timeout=45)


def fixture():
    return output('cc', '-E', '-P', 'test_policy.c', cwd=ROOT.parent/'kernel')


def clean(seed, keys, cc1):
    # Independent output check using locally generated, trusted C only.
    oracle = {}
    with tempfile.TemporaryDirectory() as d:
        for cmd, revision in sorted(keys):
            check_key(cmd, revision)
            body = f'\nconst unsigned axiom_build[2] = {{{cmd},{revision}}};\n'.encode()
            Path(d, 'unit.i').write_bytes(seed+body)
            output(cc1, '-quiet', '-fpreprocessed', '-O2', 'unit.i', '-o', 'unit.s', cwd=d)
            output('/usr/bin/as', 'unit.s', '-o', 'unit.o', cwd=d)
            output('cc', 'unit.o', '-o', 'unit', cwd=d)
            require(output('./unit', cwd=d) == b'5 policy assertions passed (native C, not BPF)\n',
                    'invalid reference')
            oracle[cmd, revision] = sha256(Path(d, 'unit.o').read_bytes()).hexdigest()
    require(len(set(oracle.values())) == len(keys), 'fixture keys collapsed')
    return oracle


def members():
    cc1 = Path(output('cc', '-print-prog-name=cc1').decode().strip())
    require(cc1.is_absolute() and cc1.is_file(), 'GCC cc1 required')
    files = {'bin/cc1': cc1, 'bin/sh': Path('/bin/dash'), 'bin/as': Path('/usr/bin/as'),
             'bin/cat': Path('/usr/bin/cat'), 'bin/sha256sum': Path('/usr/bin/sha256sum')}
    for exe in list(files.values()):
        for line in output('ldd', exe).decode().splitlines():
            require('not found' not in line, 'missing runtime')
            match = re.search(r'(/[^ ]+) \(', line)
            if match:
                lib = Path(match.group(1))
                require(lib.parts[1] in ('usr', 'lib', 'lib64') and '..' not in lib.parts,
                        'unexpected library')
                files[str(lib)[1:]] = lib
    return files


def pack(seed, files):
    stream = BytesIO()
    with tarfile.open(fileobj=stream, mode='w') as tar:
        for name, data in [('runner', (ROOT/'agent_worker.sh').read_bytes()), ('seed.i', seed)]:
            info = tarfile.TarInfo(name)
            info.mode, info.size = 0o444, len(data)
            tar.addfile(info, BytesIO(data))
        for name, path in files.items():
            info = tarfile.TarInfo(name)
            info.mode, info.size = 0o555, path.stat().st_size
            with path.open('rb') as fp:
                tar.addfile(info, fp)
    return stream.getvalue()


def docker(*args, data=None):
    return output('docker', *args, data=data).decode().strip()


def receive(proc):
    require(select.select([proc.stdout], [], [], 20)[0], 'worker timeout')
    line = proc.stdout.readline().decode().strip()
    require(line, 'worker closed')
    return line


def send(proc, line):
    proc.stdin.write((line+'\n').encode())
    proc.stdin.flush()


@contextmanager
def worker(payload):
    tag = 'axiom-replay-'+uuid.uuid4().hex
    docker('import', '-', tag, data=payload)
    try:
        cid = docker('create', '-i', '--pull=never', '--read-only', '--network=none',
                     '--user=65534:65534', '--cap-drop=ALL', '--security-opt=no-new-privileges',
                     '--tmpfs=/work:rw,nosuid,nodev,noexec,size=16m,mode=1777', '--workdir=/work',
                     '--memory=256m', '--memory-swap=256m', '--pids-limit=16',
                     '--env=PATH=/bin', '--env=TMPDIR=/work', tag, '/bin/sh', '/runner')
        require(re.fullmatch('[a-f0-9]{64}', cid), 'invalid container')
        try:
            with subprocess.Popen(['docker', 'start', '-ai', cid], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE) as proc:
                try:
                    require(receive(proc) == 'ready', 'handshake')
                    yield cid, proc
                    send(proc, 'quit')
                    require(proc.wait(timeout=8) == 0, 'worker exit')
                finally:
                    if proc.poll() is None:
                        proc.kill()
        finally:
            docker('rm', '-f', cid)
    finally:
        docker('image', 'rm', tag)


class Engine(HTTPConnection):
    """Only the locally created worker. No mount or socket access inside it."""
    def __init__(self, cid):
        require(re.fullmatch('[a-f0-9]{64}', cid), 'bad worker id')
        super().__init__('localhost', timeout=15)
        self.cid = cid
        self.connections = 0

    def connect(self):
        self.connections += 1
        client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            client.settimeout(self.timeout)
            client.connect('/var/run/docker.sock')
            self.sock = client
        except BaseException:
            client.close()
            raise

    def change(self, op):
        require(op in ('pause', 'unpause'), 'bad transition')
        self.request('POST', f'/v1.47/containers/{self.cid}/{op}', body=b'')
        response = self.getresponse()
        require(response.read() == b'' and response.status == 204, 'engine transition')
        require(self.connections == 1 and self.sock is not None, 'lost persistent channel')


def measure(cid, proc, arm, keys, oracle, engine=None):
    send(proc, 'reset')
    require(receive(proc) == 'reset', 'state leak')
    trace = []
    def change(op):
        if arm.startswith('api_'):
            engine.change(op)
        else:
            require(docker(op, cid) == cid, 'CLI transition')
    for j, key in enumerate(keys):
        check_key(*key)
        frozen = j > 0 and arm.startswith(('pause_', 'api_'))
        start = clock()
        if frozen:
            change('pause')
        due = clock()
        if frozen:
            change('unpause')
        dispatch = clock()
        send(proc, '%s %d %d' % (arm.split('_')[1], *key))
        status, digest = receive(proc).split()
        done = clock()
        hit = int(j > 0 and arm.endswith('cache') and keys[j-1] == key)
        require(status == str(hit) and digest == oracle[key], 'stale or unexpected artifact')
        trace.append([due-start if frozen else 0, dispatch-due if frozen else 0,
                      done-dispatch, hit])
    return trace


def run(api=False):
    plan = list(api_schedule() if api else schedule())
    seed, files = fixture(), members()
    keys = {key for *_, seq in plan for key in seq}
    oracle = clean(seed, keys, files['bin/cc1'])
    print('REPLAY_META '+json.dumps(dict(arch=platform.machine(), kernel=platform.release(),
          docker=docker('version', '--format', '{{.Server.Version}}'),
          compiler=output('cc', '--version').decode().splitlines()[0],
          cpus=sorted(os.sched_getaffinity(0)), seed=sha256(seed).hexdigest(),
          sha=os.getenv('GITHUB_SHA'), run=os.getenv('GITHUB_RUN_ID'),
          reference=[[a,b,d] for (a,b),d in oracle.items()])), flush=True)
    with worker(pack(seed, files)) as (cid, proc):
        engine = Engine(cid) if api else None
        try:
            if api:
                engine.change('pause')
                engine.change('unpause')
            for i, (_, _, _, arm, seq) in enumerate(plan):
                trace = measure(cid, proc, arm, seq, oracle, engine)
                print('TOOL '+json.dumps([i, trace], separators=(',', ':')), flush=True)
        finally:
            if engine is not None:
                engine.close()


if __name__ == '__main__':
    run(api='--api' in sys.argv)
