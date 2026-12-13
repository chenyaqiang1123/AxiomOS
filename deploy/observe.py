"""Entrypoint for a composed observation-only zipapp."""
import argparse
import json
import os
import sys

from axiom_core import Observe, cli_status, event_sink, supervise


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
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--event-log')
    parser.add_argument('--exit-mode', choices=['auto', 'pidfd', 'poll'], default='auto')
    parser.add_argument('command', nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if len(args.command) < 2 or args.command[0] != '--':
        parser.error('expected -- COMMAND [ARG ...]')
    if os.geteuid() == 0:
        sys.exit('use an unprivileged account')
    try:
        with event_sink(args.event_log) as emit:
            rc = supervise(args.command[1:], Observe(), emit, compose(PROFILE),
                           exit_mode=args.exit_mode, passthrough=args.event_log is not None,
                           include_usage='process' in PROFILE['required'] + PROFILE['optional'])
    except FileExistsError as error:
        parser.error(str(error))
    except MissingCounter as error:
        print(f'required counter unavailable: {error}', file=sys.stderr)
        return 78
    return cli_status(rc)


if __name__ == '__main__':
    sys.exit(main())
