"""Atomically capture the deterministic pin-authority sweep."""
import json
import os
from pathlib import Path
import sys
from .pin_authority import run, check

def capture(target):
    target=Path(target)
    if target.exists(): raise FileExistsError(target)
    temporary=target.with_name(target.name+".tmp")
    try:
        rows=list(run()); check(len(rows)==400,"incomplete sweep")
        data=b"".join((json.dumps(r,sort_keys=True,separators=(",",":"))+"\n").encode() for r in rows)
        check(len(data)<=1024*1024,"capture exceeds 1 MiB")
        with temporary.open("xb") as f: f.write(data); f.flush(); os.fsync(f.fileno())
        os.replace(temporary,target)
    except BaseException:
        try: temporary.unlink()
        except FileNotFoundError: pass
        raise
if __name__=="__main__":
    if len(sys.argv)!=2: raise SystemExit("usage: python3 -m benchmark.pin_authority_capture OUTPUT")
    capture(sys.argv[1])
