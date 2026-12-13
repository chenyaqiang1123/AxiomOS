"""Entrypoint for a composed observation-only zipapp."""
import json
import os
import sys

from axiom_core import Observe, supervise


class MissingCounter(RuntimeError):
    pass


def compose(profile):
    selected = set(profile['required'] + profile['optional'])
    readers = {}
    if 'process' in selected:
        from axiom_proc import process_sample
        readers['process'] = process_sample
    if 'leader' in selected:
        from axiom_sched import thread_sched_cpu_ns
        readers['leader'] = thread_sched_cpu_ns

    def collect(pid, initial):
        if not readers:
            return None
        data = {}
        missing = []
        for key, reader in readers.items():
            value = reader(pid)
            if value is None:
                missing.append(key)
            if key == 'leader':
                data['leader_sched_cpu_ns'] = value
            elif value is not None:
                data.update(value)
        if initial:
            unavailable = set(missing).intersection(profile['required'])
            if unavailable:
                raise MissingCounter(', '.join(sorted(unavailable)))
        if missing:
            data['unavailable'] = missing
        return data

    return collect


def main():
    from selection import PROFILE
    if sys.argv[1:] == ['--describe']:
        print(json.dumps(PROFILE, sort_keys=True))
        return 0
    args = sys.argv[1:]
    mode = 'auto'
    if len(args) >= 2 and args[0] == '--exit-mode':
        mode, args = args[1], args[2:]
    if mode not in ('auto', 'pidfd', 'poll') or len(args) < 2 or args[0] != '--':
        sys.exit('usage: python3 -I observe.pyz [--exit-mode auto|pidfd|poll] -- COMMAND [ARG ...]')
    if os.geteuid() == 0:
        sys.exit('use an unprivileged account')
    try:
        rc = supervise(args[1:], Observe(),
                       lambda event: print(json.dumps(event), flush=True), compose(PROFILE),
                       exit_mode=mode)
    except MissingCounter as error:
        print(f'required counter unavailable: {error}', file=sys.stderr)
        return 78
    return rc if rc >= 0 else 128 - rc


if __name__ == '__main__':
    sys.exit(main())
