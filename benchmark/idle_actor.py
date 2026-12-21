"""Disposable, deterministic Linux worker and periodic co-tenant. No user data."""
import hashlib
import os
import sys
import time


def now():
    return time.monotonic_ns() // 1000


def until(t):
    delay = t - now()
    if delay > 0:
        time.sleep(delay / 1e6)


def worker():
    import sqlite3
    db = sqlite3.connect(':memory:')
    db.execute('CREATE TABLE docs(id INTEGER PRIMARY KEY, body BLOB)')
    # 12 MiB of reconstructible documents plus SQLite pages.
    db.executemany('INSERT INTO docs VALUES (?, ?)',
                   ((i, i.to_bytes(4, 'little') * 1024) for i in range(3072)))
    db.commit()
    print(time.process_time_ns() // 1000, flush=True)
    for request in sys.stdin:
        request = request.strip()
        if request == 'exit':
            break
        if request != 'query':
            raise ValueError('invalid request')
        digest = hashlib.sha256()
        for (body,) in db.execute('SELECT body FROM docs ORDER BY id'):
            digest.update(body)
        print(digest.hexdigest(), flush=True)
    db.close()


def peer():
    import json
    block = b'p' * 4096
    check = hashlib.sha256(block).digest()
    print('ready', flush=True)
    start = int(input())
    times = []
    for i in range(350):
        due = start + i * 1000
        until(due)
        end = time.process_time_ns() + 150_000
        while time.process_time_ns() < end:
            if hashlib.sha256(block).digest() != check:
                raise RuntimeError('incorrect peer result')
        times.append(now() - due)
    print(json.dumps(times), flush=True)


if __name__ == '__main__':
    os.sched_setaffinity(0, {int(sys.argv[2])})
    {'worker': worker, 'peer': peer}[sys.argv[1]]()
