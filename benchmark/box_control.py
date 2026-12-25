"""Narrow host-side helper for a single owned Docker worker on a disposable VM."""
import ctypes as ct
import errno
import json
import mmap
import os
from pathlib import Path
import re
import sys
import time

MIB = 1 << 20
FULL, HOT = 24 * MIB, 3 * MIB


def require(ok, msg):
    if not ok:
        raise RuntimeError(msg)


def now():
    return time.monotonic_ns() // 1000


def scope(cid, line):
    require(re.fullmatch('[0-9a-f]{64}', cid), 'bad id')
    path = '/system.slice/docker-' + cid + '.scope'
    require(line.strip() == '0::' + path, 'not the selected systemd container')
    return Path('/sys/fs/cgroup' + path)


def fields(path):
    return {k: int(v) for k, v in (line.split() for line in path.read_text().splitlines())}


def snapshot(group):
    stat = fields(group / 'memory.stat')
    return [int((group / k).read_text()) for k in ('memory.current', 'memory.swap.current')] + [
        stat[k] for k in ('anon', 'file')]


def change(group, frozen):
    (group / 'cgroup.freeze').write_text('1' if frozen else '0')
    end = now() + 3_000_000
    while now() < end:
        if fields(group / 'cgroup.events')['frozen'] == int(frozen):
            return
        time.sleep(.0002)
    raise RuntimeError('freeze transition timed out')


class Region(ct.Structure):
    _fields_ = [('start', ct.c_void_p), ('size', ct.c_size_t)]


def advise(fd, addresses, size, offset=0):
    require((size, offset) in ((FULL, 0), (HOT, 0), (HOT, FULL-HOT),
                               (FULL-HOT, HOT), (FULL-HOT, 0)), 'invalid advice range')
    func = ct.CDLL(None, use_errno=True).process_madvise
    func.argtypes = [ct.c_int, ct.POINTER(Region), ct.c_size_t, ct.c_int, ct.c_uint]
    func.restype = ct.c_ssize_t
    read = []
    for address in addresses:
        n = func(fd, ct.byref(Region(address + offset, size)), 1, mmap.MADV_WILLNEED, 0)
        if n < 0:
            raise OSError(ct.get_errno(), 'process_madvise')
        require(n == size, 'partial advice')
        read.append(n)
    return sum(read)


def verify(group, pid):
    require((group / 'cgroup.procs').read_text().split() == [str(pid)], 'unexpected processes')
    require((group / 'memory.max').read_text().strip() == str(192*MIB), 'unexpected memory limit')
    require(int((group / 'memory.swap.max').read_text()) == 64*MIB, 'unexpected swap limit')
    require(Path(f'/proc/{pid}/cmdline').read_bytes() == b'/worker\0', 'worker mismatch')


def run(cid, pid, addresses):
    require(pid > 1 and len(set(addresses)) == len(addresses) == 2
            and all(a > 0 and a % mmap.PAGESIZE == 0 for a in addresses), 'bad worker')
    fd = os.pidfd_open(pid)
    group = scope(cid, Path(f'/proc/{pid}/cgroup').read_text())
    verify(group, pid)
    require(not fields(group / 'cgroup.events')['frozen'], 'already frozen')
    require((group / 'memory.reclaim').exists(), 'reclaim unavailable')
    print('ready', flush=True)
    frozen = False
    first = None
    try:
        for line in sys.stdin:
            op = line.strip()
            verify(group, pid)
            t = now()
            result = 0
            if op == 'freeze' and not frozen:
                frozen = True
                change(group, True)
            elif op == 'thaw' and frozen:
                change(group, False)
                frozen = False
            elif op == 'read':
                result = snapshot(group)
            elif op == 'reclaim' and frozen:
                try:
                    (group / 'memory.reclaim').write_text(f'{36*MIB} swappiness=100')
                except OSError as exc:
                    if exc.errno != errno.EAGAIN:
                        raise
                    result = exc.errno
            elif op in ('full', 'hot', 'wrong') and frozen and first is None:
                first = op
                result = advise(fd, addresses, FULL if op == 'full' else HOT,
                                FULL-HOT if op == 'wrong' else 0)
            elif op == 'rest' and not frozen and first in ('hot', 'wrong'):
                result = advise(fd, addresses, FULL-HOT, HOT if first == 'hot' else 0)
                first = 'done'
            elif op == 'end' and not frozen:
                break
            else:
                raise ValueError('bad control sequence')
            print(json.dumps([now()-t, result]), flush=True)
    finally:
        if frozen:
            change(group, False)
        os.close(fd)


if __name__ == '__main__':
    run(sys.argv[1], int(sys.argv[2]), list(map(int, sys.argv[3:])))
