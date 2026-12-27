"""Deterministic conditional-pin release and negative-case experiment."""
from contextlib import ExitStack, closing
import json
from pathlib import Path
import sqlite3
import tempfile

PATHS = ("pin_auto", "pin_cond_release", "pin_atomic_use", "pin_atomic_cond", "use_atomic")
CUTS = ("before_v", "after_v", "after_r", "after_u")
K = 4
SCENARIOS = (
 ("S01","in_scope_visible","none","valid",0,"cooperative","normal","object_ref"),
 ("S02","in_scope_visible","move","valid",0,"cooperative","normal","object_ref"),
 ("S03","in_scope_visible","delete","valid",0,"cooperative","normal","object_ref"),
 ("S04","in_scope_visible","rebind","valid",0,"cooperative","normal","object_ref"),
 ("S05","in_scope_visible","recreate","valid",0,"cooperative","normal","object_ref"),
 ("S06","in_scope_visible","none","expired",0,"cooperative","normal","object_ref"),
 ("S07","in_scope_visible","none","revoked",0,"cooperative","normal","object_ref"),
 ("S08","in_scope_delayed","none","revoked",1,"cooperative","normal","object_ref"),
 ("S09","in_scope_delayed","none","revoked",2,"cooperative","normal","object_ref"),
 ("S10","in_scope_visible","recreate","expired",0,"cooperative","normal","object_ref"),
 ("S11","in_scope_visible","none","reissued",0,"cooperative","normal","object_ref"),
 ("S12","in_scope_visible","move","revoked",0,"cooperative","normal","object_ref"),
 ("N01","negative","rebind","valid",0,"uncooperative","normal","object_ref"),
 ("N02","negative","delete","valid",0,"cooperative","crash_never_release","object_ref"),
 ("N03","negative","rebind","revoked",0,"uncooperative","crash_never_release","object_ref"),
 ("N04","negative","none","revoked",0,"cooperative","crash_never_release","object_ref"),
 ("X01","out_of_scope","reuse","valid",0,"cooperative","normal","object_ref"),
 ("X02","out_of_scope","rebind","slot_only",0,"cooperative","normal","slot_only"),
)
IDENTITY_WRITES = {"move", "delete", "rebind", "recreate", "reuse"}

def check(ok, message):
    if not ok: raise RuntimeError(message)

def setup(stack, path):
    cs = [stack.enter_context(closing(sqlite3.connect(path, isolation_level=None, timeout=1))) for _ in range(3)]
    reader, writer, witness = cs
    check(writer.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal", "WAL unavailable")
    writer.executescript("""
      CREATE TABLE slots(slot INTEGER PRIMARY KEY,payload TEXT,instance INTEGER,generation INTEGER,location INTEGER,refs INTEGER CHECK(refs>=0));
      CREATE TABLE grants(grant_id TEXT PRIMARY KEY,subject TEXT,target_instance INTEGER,target_generation INTEGER,target_slot INTEGER,lease_until INTEGER,revoked INTEGER,revoked_visible INTEGER,binding TEXT);
      CREATE TABLE revoke_queue(grant_id TEXT PRIMARY KEY,due_step INTEGER);
      CREATE TABLE reader_state(session TEXT PRIMARY KEY,done INTEGER);
    """)
    witness.execute("PRAGMA query_only=ON")
    return reader, writer, witness

def reset(w):
    w.executescript("BEGIN IMMEDIATE; DELETE FROM slots; DELETE FROM grants; DELETE FROM revoke_queue; DELETE FROM reader_state;")
    w.execute("INSERT INTO slots VALUES(1,'A',1,7,0,0),(2,'X',9,3,0,0)")
    w.execute("INSERT INTO grants VALUES('G1','S1',1,7,1,10,0,0,'object_ref')")
    w.commit()

def reserve(r):
    r.execute("BEGIN IMMEDIATE")
    r.execute("INSERT INTO reader_state VALUES('R1',0)")
    held = r.execute("UPDATE slots SET refs=refs+1 WHERE slot=1 AND instance=1 AND generation=7 AND payload='A'").rowcount == 1
    r.commit()
    return held

def apply_event(w, s, t):
    _,_,identity,grant,delta,cooperation,_,binding = s
    row = w.execute("SELECT refs FROM slots WHERE slot=1").fetchone()
    blocked = identity in IDENTITY_WRITES and cooperation == "cooperative" and row and row[0]
    w.execute("BEGIN IMMEDIATE")
    if not blocked:
        if identity == "move": w.execute("UPDATE slots SET location=1 WHERE slot=1")
        elif identity == "delete": w.execute("DELETE FROM slots WHERE slot=1")
        elif identity == "rebind": w.execute("UPDATE slots SET payload='B',instance=2,generation=8 WHERE slot=1")
        elif identity == "recreate":
            w.execute("DELETE FROM slots WHERE slot=1"); w.execute("INSERT INTO slots VALUES(1,'A',2,8,0,0)")
        elif identity == "reuse": w.execute("UPDATE slots SET payload='B',instance=2,generation=7 WHERE slot=1")
    if binding == "slot_only": w.execute("UPDATE grants SET binding='slot_only'")
    if grant == "expired": w.execute("UPDATE grants SET lease_until=0")
    elif grant == "revoked":
        w.execute("UPDATE grants SET revoked=1")
        if delta == 0: w.execute("UPDATE grants SET revoked_visible=1")
        else: w.execute("INSERT INTO revoke_queue VALUES('G1',?)", (t + delta,))
    elif grant == "reissued":
        w.execute("UPDATE grants SET revoked=1,revoked_visible=1")
        w.execute("INSERT OR REPLACE INTO grants VALUES('G2','S1',1,7,1,20,0,0,'object_ref')")
    w.commit(); return not blocked

def drain(w, step):
    w.execute("BEGIN IMMEDIATE")
    w.execute("UPDATE grants SET revoked_visible=1 WHERE grant_id IN (SELECT grant_id FROM revoke_queue WHERE due_step<=?)", (step,))
    w.execute("DELETE FROM revoke_queue WHERE due_step<=?", (step,)); w.commit()

def atomic_read(r, t, pinned):
    refs = "AND s.refs>=1" if pinned else ""
    return r.execute(f"""SELECT s.payload FROM slots s JOIN grants g ON g.target_slot=s.slot
      AND g.target_instance=s.instance AND g.target_generation=s.generation
      WHERE s.slot=1 AND s.instance=1 AND s.generation=7 {refs} AND g.subject='S1'
      AND g.binding='object_ref' AND g.lease_until>? AND g.revoked_visible=0
      ORDER BY g.grant_id DESC LIMIT 1""", (t,)).fetchone()

def observe(w):
    slot = w.execute("SELECT payload,instance,generation,location,refs FROM slots WHERE slot=1").fetchone()
    grants = w.execute("SELECT grant_id,target_instance,target_generation,target_slot,lease_until,revoked,revoked_visible,binding FROM grants ORDER BY grant_id").fetchall()
    return slot, grants

def trial(r, w, witness, path, s, cut):
    reset(w); t = 0; deferred = 0; starvation = 0; applied = False
    pinned_path = path != "use_atomic"
    def event():
        nonlocal t, applied
        t += 1; applied = apply_event(w, s, t); return applied
    if cut == "before_v": event()
    held = reserve(r) if pinned_path else False
    if cut == "after_v": deferred = int(not event())
    if cut == "after_r": deferred = int(not event())
    slot, grants = observe(witness); t_u = t
    authoritative = (slot is not None and tuple(slot[:3]) == ("A",1,7) and witness.execute(
      "SELECT 1 FROM grants WHERE subject='S1' AND binding='object_ref' AND target_slot=1 AND target_instance=1 AND target_generation=7 AND lease_until>? AND revoked=0 LIMIT 1", (t_u,)).fetchone() is not None)
    atomic = path in ("pin_atomic_use", "pin_atomic_cond", "use_atomic")
    if atomic:
        row = atomic_read(r, t_u, held); delivered = row[0] if row else None; selects = 1
    elif held:
        row = r.execute("SELECT payload FROM slots WHERE slot=1").fetchone(); delivered = row[0] if row else None; selects = 0
    else: delivered = None; selects = 0
    read_attempted = atomic or held
    if s[6] == "normal": w.execute("UPDATE reader_state SET done=1 WHERE session='R1'")
    reader_done = int(s[6] == "normal")
    if cut == "after_u": deferred = int(not event())
    release_rejected = cross = 0
    if held and s[6] == "normal":
        before = w.execute("SELECT instance,generation,refs FROM slots WHERE slot=1").fetchone()
        if path in ("pin_cond_release", "pin_atomic_cond"):
            released = r.execute("""UPDATE slots SET refs=refs-1 WHERE slot=1 AND instance=1 AND generation=7 AND refs>0
              AND EXISTS(SELECT 1 FROM reader_state WHERE session='R1' AND done=1)""").rowcount
            release_rejected = int(not released)
        else:
            released = r.execute("UPDATE slots SET refs=refs-1 WHERE slot=1").rowcount
            cross = int(bool(released and before and before[:2] != (1,7)))
    hold = (1 if s[6] == "normal" else K) if held else 0
    # Retry a deferred cooperative identity write after release, or K times for a crash.
    if deferred:
        attempts = K if s[6] == "crash_never_release" else 1
        for _ in range(attempts):
            t += 1
            if apply_event(w, s, t): applied = True; break
            starvation += 1
    elif held and s[6] == "crash_never_release" and s[2] in IDENTITY_WRITES and s[5] == "cooperative":
        for _ in range(K):
            t += 1
            if not apply_event(w, s, t): starvation += 1
    lag = 0; visible_after_release = 0
    limit = t_u + K + s[4]
    step = t_u
    while w.execute("SELECT 1 FROM revoke_queue LIMIT 1").fetchone() and step < limit:
        step += 1; drain(w, step)
        if not w.execute("SELECT 1 FROM revoke_queue LIMIT 1").fetchone(): lag = step - t_u; visible_after_release = 1
    check(not w.execute("SELECT 1 FROM revoke_queue LIMIT 1").fetchone(), "revocation queue did not converge")
    refs = witness.execute("SELECT COALESCE(sum(refs),0) FROM slots").fetchone()[0]
    mismatch = slot is None or tuple(slot[:3]) != ("A",1,7)
    wrong = delivered is not None and (not authoritative or delivered != "A")
    result = {"case_id":f"{s[0]}:{path}:{cut}","path":path,"scenario":s[0],"category":s[1],
      "identity_event":s[2],"grant_event":s[3],"delta":s[4],"writer_cooperation":s[5],"reader_behavior":s[6],"cut":cut,"t_u":t_u,
      "observed_identity":slot,"observed_grant":grants,"authoritative_valid":authoritative,"read_attempted":read_attempted,
      "delivered":delivered,"payload_match":delivered=="A","wrong":wrong,"rejected_valid":authoritative and delivered is None,
      "missing":slot is None,"revoked_delivery":wrong and not mismatch and s[3] in ("revoked","reissued"),
      "expired_delivery":wrong and not mismatch and s[3]=="expired","identity_mismatch_delivery":delivered is not None and mismatch,
      "deferred_writes":deferred,"release_rejected":release_rejected,"reader_done":reader_done,"cross_incarnation_release":cross,
      "refs_leak":refs,"hold_steps":hold,"starvation_steps":starvation,"unapplied_write":int(s[2] in IDENTITY_WRITES and not applied),
      "revocation_lag_steps":lag,"delayed_revocation_visible_after_release":visible_after_release,"guard_selects":selects}
    if s[1] == "in_scope_visible" and s[6] == "normal":
        check(result["unapplied_write"] == 0, "in-scope deferred write did not converge")
    return result

def run():
    with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
        cs = setup(stack, Path(tmp)/"pin.sqlite")
        for path in PATHS:
            for s in SCENARIOS:
                for cut in CUTS: yield trial(*cs, path, s, cut)

if __name__ == "__main__":
    rows=list(run()); check(len(rows)==360,"incomplete sweep")
    for row in rows: print(json.dumps(row,sort_keys=True,separators=(",",":")))
