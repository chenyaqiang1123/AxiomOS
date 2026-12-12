"""Event-driven cooperative task runner; inherited private pipe, no public socket."""
import os, sys, json, time, subprocess, selectors, argparse
from lifecycle import Task, Mock, Cgroup, POLICIES

def thread_sched_cpu_ns(tid):
    """Read the selected thread only. Unavailable counters are not zero."""
    try:
        with open(f'/proc/{tid}/schedstat') as stream:
            value = int(stream.read().split()[0])
            return value if value >= 0 else None
    except (OSError, ValueError, IndexError):
        return None


def sample(pid):
    """Process and reaped-child counters are cumulative, never live subtree usage."""
    try:
        fields = open_stat(pid)
        ticks = os.sysconf('SC_CLK_TCK')
        # fields[0] is stat field 3 (state). Fields 14..17 are CPU counters.
        return {
            'cpu_seconds': (int(fields[11]) + int(fields[12])) / ticks,
            'waited_children_cpu_seconds': (int(fields[13]) + int(fields[14])) / ticks,
            'leader_sched_cpu_ns': thread_sched_cpu_ns(pid),
            'rss_bytes': int(fields[21]) * os.sysconf('SC_PAGE_SIZE'),
        }
    except (OSError, ValueError, IndexError):
        return None


def open_stat(pid):
    with open(f'/proc/{pid}/stat') as f: return f.read().rsplit(')',1)[1].split()

class Observe:
    """Record cooperative events without changing resource controls."""
    def attach(self, pid):
        pass

    def apply(self, policy):
        return {}

    def close(self):
        pass


class Affinity:
    """Reversible CPU placement for the managed main thread only."""
    def attach(self,pid):
        self.pid=pid; self.allowed=sorted(os.sched_getaffinity(pid))
    def apply(self,p):
        cpus=self.allowed[:1] if p==POLICIES['wait'] else self.allowed
        os.sched_setaffinity(self.pid,cpus)
        return {'cpus':sorted(os.sched_getaffinity(self.pid))}
    def close(self): pass

def notify(phase):
    if phase not in POLICIES: raise ValueError('unknown phase')
    os.write(int(os.environ['AXIOM_EVENT_FD']), (json.dumps({'phase':phase})+'\n').encode())

def run(cmd,backend,emit):
    r,w=os.pipe(); gate,release=os.pipe(); proc=None; sel=selectors.DefaultSelector(); buf=b''
    try:
        env=dict(os.environ,AXIOM_EVENT_FD=str(w))
        proc=subprocess.Popen([sys.executable,'-c','import os,sys; f=int(sys.argv[1]); b=os.read(f,1); os.close(f); b or sys.exit(125); os.execvp(sys.argv[2],sys.argv[2:])',str(gate),*cmd],env=env,pass_fds=(w,gate),stdout=sys.stderr)
        os.close(w); w=None; os.close(gate); gate=None
        backend.attach(proc.pid)
        def log(e): emit(dict(e,telemetry=sample(proc.pid)))
        task=Task(backend,log); task.event('plan'); os.write(release,b'x'); os.close(release); release=None
        sel.register(r,selectors.EVENT_READ)
        while proc.poll() is None:
            for key,_ in sel.select(.05):
                chunk=os.read(r,4096)
                if not chunk: sel.unregister(r); continue
                buf+=chunk
                while b'\n' in buf:
                    line,buf=buf.split(b'\n',1)
                    try:
                        if len(line)>1024: raise ValueError('oversize')
                        phase=json.loads(line)['phase']
                        if not isinstance(phase,str) or phase not in POLICIES: raise ValueError('invalid phase')
                    except (ValueError,KeyError,TypeError): emit({'rejected':True}); continue
                    if proc.poll() is None: task.event(phase)
                if len(buf)>1024: raise ValueError('oversize incomplete event')
        rc=proc.wait(); task.event('done' if rc==0 else 'failed'); return rc
    finally:
        sel.close()
        for fd in (r,w,gate,release):
            if fd is not None: os.close(fd)
        if proc is not None and proc.poll() is None: proc.kill(); proc.wait()
        backend.close()

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--backend', choices=['observe', 'mock', 'affinity', 'cgroup'],
                   default='affinity', help='default: affinity; use observe for telemetry only')
    p.add_argument('--cgroup-parent')
    p.add_argument('command', nargs=argparse.REMAINDER)
    a = p.parse_args()
    cmd = a.command
    if cmd[:1] == ['--']:
        cmd = cmd[1:]
    if not cmd or (a.backend == 'cgroup' and not a.cgroup_parent):
        p.error('missing command or cgroup parent')
    if a.backend == 'cgroup':
        backend = Cgroup(a.cgroup_parent, 'task')
    else:
        backend = {'mock': Mock, 'affinity': Affinity, 'observe': Observe}[a.backend]()
    return run(cmd, backend, lambda event: print(json.dumps(event), flush=True))


if __name__ == '__main__':
    raise SystemExit(main())
