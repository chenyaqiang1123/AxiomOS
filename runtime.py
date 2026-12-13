"""Source CLI for observation and experimental controls."""
import argparse
import os

from axiom_core import Observe, cli_status, event_sink, notify, supervise
from axiom_proc import open_stat, process_sample
from axiom_sched import thread_sched_cpu_ns
from lifecycle import Cgroup, Mock, POLICIES, Task


def sample(pid):
    data = process_sample(pid, open_stat)
    if data is not None:
        data['leader_sched_cpu_ns'] = thread_sched_cpu_ns(pid)
    return data


def run(cmd, backend, emit, *, exit_mode="auto", passthrough=False):
    return supervise(cmd, backend, emit, lambda pid, initial: sample(pid),
                     POLICIES, exit_mode=exit_mode, passthrough=passthrough)


class Affinity:
    """Reversible CPU placement for the managed main thread only."""
    def attach(self,pid):
        self.pid=pid; self.allowed=sorted(os.sched_getaffinity(pid))
    def apply(self,p):
        cpus=self.allowed[:1] if p==POLICIES['wait'] else self.allowed
        os.sched_setaffinity(self.pid,cpus)
        return {'cpus':sorted(os.sched_getaffinity(self.pid))}
    def close(self): pass

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--backend', choices=['observe', 'mock', 'affinity', 'cgroup'],
                   default='affinity', help='default: affinity; use observe for telemetry only')
    p.add_argument('--cgroup-parent')
    p.add_argument('--event-log', help='new JSONL file, preserving workload stdout and stderr')
    p.add_argument('--exit-mode', choices=['auto', 'pidfd', 'poll'], default='auto')
    p.add_argument('command', nargs=argparse.REMAINDER)
    a = p.parse_args()
    cmd = a.command
    if cmd[:1] == ['--']:
        cmd = cmd[1:]
    if not cmd or (a.backend == 'cgroup' and not a.cgroup_parent):
        p.error('missing command or cgroup parent')
    try:
        with event_sink(a.event_log) as emit:
            if a.backend == 'cgroup':
                backend = Cgroup(a.cgroup_parent, 'task')
            else:
                backend = {'mock': Mock, 'affinity': Affinity, 'observe': Observe}[a.backend]()
            return cli_status(run(cmd, backend, emit, exit_mode=a.exit_mode,
                                  passthrough=a.event_log is not None))
    except FileExistsError as error:
        p.error(str(error))


if __name__ == '__main__':
    raise SystemExit(main())
