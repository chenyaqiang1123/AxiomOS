"""Task lifecycle controller; only allowlisted policies, no generated code."""
import os, json, time, subprocess, argparse, sys
from pathlib import Path
from dataclasses import dataclass

@dataclass(frozen=True)
class Policy:
    weight: int
    quota: str

POLICIES = {'plan':Policy(100,'max 100000'), 'compile':Policy(200,'max 100000'), 'test':Policy(150,'max 100000'), 'wait':Policy(20,'20000 100000')}

class Cgroup:
    def __init__(self, parent, name):
        import uuid
        self.path = Path(parent) / ('axiom-'+uuid.uuid4().hex)
        self.path.mkdir()
        try:
            self.read()
        except Exception:
            self.path.rmdir(); raise
    def read(self):
        return {k:(self.path/k).read_text().strip() for k in ('cpu.weight','cpu.max')}
    def attach(self,pid):
        (self.path/'cgroup.procs').write_text(str(pid))
    def apply(self,policy):
        old=self.read()
        try:
            for k,v in [('cpu.weight',str(policy.weight)),('cpu.max',policy.quota)]:
                (self.path/k).write_text(v)
        except Exception:
            for k,v in old.items(): (self.path/k).write_text(v)
            raise
        return self.read()
    def close(self): self.path.rmdir()

class Mock:
    def __init__(self): self.state={}
    def attach(self,pid): pass
    def apply(self,p):
        self.state={'cpu.weight':str(p.weight),'cpu.max':p.quota}; return dict(self.state)
    def close(self): pass

class Task:
    def __init__(self,backend,emit):
        self.backend=backend; self.emit=emit; self.phase='created'; self.seq=0
    def event(self,phase):
        if self.phase in ('done','failed'): raise ValueError('terminal task')
        if phase not in POLICIES and phase not in ('done','failed'): raise ValueError('invalid phase')
        if self.phase=='created' and phase not in POLICIES: raise ValueError('task not started')
        applied=self.backend.apply(POLICIES[phase]) if phase in POLICIES else {}
        self.phase=phase; self.seq+=1
        self.emit({'seq':self.seq,'phase':phase,'monotonic_ns':time.monotonic_ns(),'backend':type(self.backend).__name__,'applied':applied})

def main():
    p=argparse.ArgumentParser(); p.add_argument('--cgroup-parent'); p.add_argument('--mock',action='store_true'); p.add_argument('--phases',default='plan,compile,test,wait'); p.add_argument('--interval',type=float,default=.2); p.add_argument('command',nargs=argparse.REMAINDER); a=p.parse_args()
    if bool(a.cgroup_parent)==a.mock: p.error('choose exactly one backend')
    phases=a.phases.split(','); cmd=a.command[1:] if a.command[:1]==['--'] else a.command
    if not cmd or any(x not in POLICIES for x in phases) or a.interval<0: p.error('invalid command or phases')
    b=Mock() if a.mock else Cgroup(a.cgroup_parent,'task'); proc=None
    def emit(e): print(json.dumps(e),flush=True)
    t=Task(b,emit)
    try:
        # Child blocks on pipe before exec, so initial placement precedes workload.
        r,w=os.pipe()
        try:
            proc=subprocess.Popen([sys.executable,'-c','import os,sys; fd=int(sys.argv[1]); token=os.read(fd,1); os.close(fd); token or sys.exit(125); os.execvp(sys.argv[2],sys.argv[2:])',str(r),*cmd],pass_fds=(r,))
            os.close(r); r=None
            b.attach(proc.pid); t.event(phases[0]); os.write(w,b'x')
        finally:
            if r is not None: os.close(r)
            os.close(w)
        for phase in phases[1:]:
            time.sleep(a.interval)
            if proc.poll() is not None: break
            t.event(phase)
        rc=proc.wait(); t.event('done' if rc==0 else 'failed'); return rc
    finally:
        if proc is not None and proc.poll() is None: proc.kill(); proc.wait()
        b.close()
if __name__=='__main__': raise SystemExit(main())
