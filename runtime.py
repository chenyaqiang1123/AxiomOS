"""Source CLI for observation and experimental controls."""
import argparse
import os
import sys

from axiom_core import Observe, cli_status, event_sink, notify, supervise
from axiom_proc import open_stat, process_sample
from axiom_sched import thread_sched_cpu_ns
from lifecycle import Cgroup, Mock, POLICIES, Task


def sample(pid):
    data = process_sample(pid, open_stat)
    if data is not None:
        data['leader_sched_cpu_ns'] = thread_sched_cpu_ns(pid)
    return data


def run(cmd, backend, emit, *, exit_mode="auto", passthrough=False, native_gate=None):
    return supervise(cmd, backend, emit, lambda pid, initial: sample(pid),
                     POLICIES, exit_mode=exit_mode, passthrough=passthrough,
                     native_gate=native_gate)


def observe_command(cmd, event_log, *, native_gate=None, exit_mode='auto'):
    """Observe one trusted argv from an existing Python caller. Return a signed status."""
    if event_log is None or isinstance(cmd, (str, bytes)) or not cmd:
        raise ValueError('a nonempty argument list and new event log are required')
    with event_sink(event_log) as emit:
        return run(cmd, Observe(), emit, passthrough=True,
                   native_gate=native_gate, exit_mode=exit_mode)


class Affinity:
    """Change only the managed child's main-thread mask; the parent mask is unchanged."""
    def attach(self,pid):
        self.pid=pid; self.allowed=sorted(os.sched_getaffinity(pid))
    def apply(self,p):
        cpus=self.allowed[:1] if p==POLICIES['wait'] else self.allowed
        os.sched_setaffinity(self.pid,cpus)
        return {'cpus':sorted(os.sched_getaffinity(self.pid))}
    def close(self):
        # supervise() kills and waits for the child before close; intentionally no-op.
        # Restoring a reaped PID could change an unrelated process after PID reuse.
        pass

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--backend', choices=['observe', 'mock', 'affinity', 'cgroup'],
                   default=None, help='default: affinity; use observe for telemetry only')
    p.add_argument('--cgroup-parent')
    p.add_argument('--native-gate', help='trusted absolute gate path with an absolute command')
    p.add_argument('--event-log', help='new JSONL file, preserving workload stdout and stderr')
    p.add_argument('--exit-mode', choices=['auto', 'pidfd', 'poll'], default='auto')
    p.add_argument('command', nargs=argparse.REMAINDER)
    a = p.parse_args()
    defaulted_backend = a.backend is None
    if defaulted_backend:
        a.backend = 'affinity'
    cmd = a.command
    if cmd[:1] == ['--']:
        cmd = cmd[1:]
    if not cmd or (a.backend == 'cgroup' and not a.cgroup_parent):
        p.error('missing command or cgroup parent')
    if a.native_gate is not None and (not os.path.isabs(a.native_gate) or not os.path.isabs(cmd[0])):
        p.error('--native-gate requires absolute paths for both gate and command')
    if defaulted_backend:
        print("runtime.py: no --backend given; using legacy 'affinity' backend, which changes "
              "the managed child's CPU affinity. Use --backend observe for telemetry only.",
              file=sys.stderr)
    try:
        with event_sink(a.event_log) as emit:
            if a.backend == 'cgroup':
                backend = Cgroup(a.cgroup_parent)
            else:
                backend = {'mock': Mock, 'affinity': Affinity, 'observe': Observe}[a.backend]()
            return cli_status(run(cmd, backend, emit, exit_mode=a.exit_mode,
                                  passthrough=a.event_log is not None, native_gate=a.native_gate))
    except FileExistsError as error:
        p.error(str(error))


if __name__ == '__main__':
    raise SystemExit(main())
