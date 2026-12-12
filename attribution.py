"""Offline reconciliation of one trusted, non-reused thread CPU clock per window."""
import json
import sys


def label(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError('expected a nonempty identifier')
    return value


def counter(n):
    if type(n) is not int or n < 0:
        raise ValueError('expected a nonnegative integer CPU clock in ns')
    return n


def reconcile(window):
    """Account exclusive slices. CPU-clock gaps stay unattributed."""
    worker = label(window['worker'])
    low, high = counter(window['start_ns']), counter(window['end_ns'])
    if high < low:
        raise ValueError('clock reset or inverted window')
    seen = {}
    for event in window['slices']:
        if label(event['worker']) != worker:
            raise ValueError('mixed clock domains')
        key = label(event['event'])
        start, end = counter(event['start_ns']), counter(event['end_ns'])
        if not low <= start < end <= high:
            raise ValueError('invalid CPU slice bounds')
        item = (start, end, label(event['task']), label(event['attempt']))
        if seen.setdefault(key, item) != item:
            raise ValueError('conflicting event replay')

    prev = low
    tasks = {}
    attempts = {}
    for start, end, task, attempt in sorted(seen.values()):
        if start < prev:
            raise ValueError('overlapping exclusive slices')
        prev = end
        tasks[task] = tasks.get(task, 0) + end - start
        entries = attempts.setdefault(task, {})
        entries[attempt] = entries.get(attempt, 0) + end - start
    return dict(worker=worker, total_ns=high - low, task_ns=tasks,
                attempt_ns=attempts, unknown_ns=high - low - sum(tasks.values()))


if __name__ == '__main__':
    try:
        print(json.dumps(reconcile(json.load(sys.stdin)), indent=2))
    except (KeyError, ValueError, TypeError) as exc:
        sys.exit(f'invalid accounting window: {exc}')
