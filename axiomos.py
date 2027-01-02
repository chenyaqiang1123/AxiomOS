#!/usr/bin/env python3
"""Userspace prototype: task lifecycle policy dispatch, bounded policy selection.
Uses the nice utility instead of preexec_fn to avoid multithreaded fork risks.
"""
import argparse, json, subprocess, time
from dataclasses import dataclass
from axiom_core import cli_status

@dataclass(frozen=True)
class Policy:
    name: str
    nice: int

POLICIES = {'interactive': Policy('interactive',0), 'batch':Policy('batch',5), 'waiting':Policy('waiting',10)}
PHASES = {'plan':'interactive','compile':'batch','test':'interactive','wait':'waiting'}

def run(phase, command, dry=False):
    policy=POLICIES[PHASES[phase]]
    start=time.monotonic()
    event={'phase':phase,'policy':policy.name,'nice':policy.nice,'backend':'linux-nice','dry_run':dry}
    if not dry:
        p=subprocess.run(['nice','-n',str(policy.nice),'--',*command])
        event.update(exit_code=p.returncode,elapsed_ms=round((time.monotonic()-start)*1000,2))
    print(json.dumps(event),flush=True)
    return event.get('exit_code',0)

def main():
    p=argparse.ArgumentParser(); p.add_argument('--phase',choices=PHASES,required=True); p.add_argument('--dry-run',action='store_true'); p.add_argument('command',nargs=argparse.REMAINDER); a=p.parse_args(); cmd=a.command
    if cmd and cmd[0]=='--': cmd=cmd[1:]
    if not cmd and not a.dry_run: p.error('command required')
    return run(a.phase,cmd,a.dry_run)
if __name__=='__main__': raise SystemExit(cli_status(main()))
