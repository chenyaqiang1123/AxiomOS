"""Deterministic U-to-consume revalidation experiment."""
from contextlib import ExitStack, closing
from pathlib import Path
import sqlite3
import tempfile

PATHS = ("blind_consume", "auth_u_blind_consume", "revalidate_u2",
         "revalidate_u2_auth_read", "revalidate_u2_barrier")
SCENARIOS = (
 ("S01","H1","valid","none",None,0,"cooperative",1),
 ("S02","H1","visible","revoke",0,0,"cooperative",1),
 ("S03","H1","delayed","revoke",0,2,"cooperative",1),
 ("S04","H1","visible","revoke",1,0,"cooperative",1),
 ("S05","H1","delayed","revoke",1,3,"cooperative",1),
 ("S06","H1","lease","expire",0,0,"cooperative",1),
 ("X01","H2","toctou","revoke","u2",0,"cooperative",1),
 ("X02","H2","post_effect","revoke","effect",0,"cooperative",1),
 ("X03","H2","identity","rebind",1,0,"cooperative",1),
 ("X04","H2","unavailable","none",None,0,"cooperative",0),
 ("X05","H2","barrier_cost","revoke_g0",1,5,"cooperative",1),
 ("X06","H2","negative","revoke",1,1,"uncooperative",1),
)

def check(ok, message):
    if not ok: raise RuntimeError(message)

def setup(stack, path):
    cs = [stack.enter_context(closing(sqlite3.connect(path, isolation_level=None))) for _ in range(3)]
    reader, writer, witness = cs
    check(writer.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal", "WAL unavailable")
    writer.executescript("""
    CREATE TABLE slots(slot INTEGER PRIMARY KEY,payload TEXT,instance INTEGER,generation INTEGER,location INTEGER,refs INTEGER);
    CREATE TABLE grants(grant_id TEXT PRIMARY KEY,subject TEXT,target_instance INTEGER,target_generation INTEGER,target_slot INTEGER,lease_until INTEGER,revoked INTEGER,revoked_visible INTEGER,binding TEXT,rev_epoch INTEGER,visible_epoch INTEGER);
    CREATE TABLE revoke_queue(grant_id TEXT PRIMARY KEY,due_step INTEGER);
    CREATE TABLE effects(step INTEGER PRIMARY KEY,payload TEXT);""")
    witness.execute("PRAGMA query_only=ON")
    return reader, writer, witness

def reset(w):
    w.executescript("BEGIN IMMEDIATE; DELETE FROM effects; DELETE FROM revoke_queue; DELETE FROM grants; DELETE FROM slots;")
    w.execute("INSERT INTO slots VALUES(1,'A',1,7,0,0),(2,'X',9,3,0,0)")
    w.execute("INSERT INTO grants VALUES('G1','S1',1,7,1,10,0,0,'object_ref',0,0),('G0','S0',9,3,2,10,0,0,'object_ref',0,0)")
    w.commit()

def revoke(w, gid, step, delta, cooperation):
    w.execute("UPDATE grants SET revoked=1,rev_epoch=rev_epoch+1 WHERE grant_id=?", (gid,))
    if delta == 0:
        w.execute("UPDATE grants SET revoked_visible=1,visible_epoch=rev_epoch WHERE grant_id=?", (gid,))
    elif cooperation == "cooperative":
        w.execute("INSERT INTO revoke_queue VALUES(?,?)", (gid, step + delta))

def event(w, scenario, step):
    kind, delta, cooperation = scenario[3], scenario[5], scenario[6]
    w.execute("BEGIN IMMEDIATE")
    if kind == "revoke": revoke(w, "G1", step, delta, cooperation)
    elif kind == "revoke_g0": revoke(w, "G0", step, delta, cooperation)
    elif kind == "expire": w.execute("UPDATE grants SET lease_until=2 WHERE grant_id='G1'")
    elif kind == "rebind": w.execute("UPDATE slots SET payload='B',instance=2,generation=8 WHERE slot=1")
    w.commit()

def drain(w, step):
    w.execute("BEGIN IMMEDIATE")
    w.execute("UPDATE grants SET revoked_visible=1,visible_epoch=rev_epoch WHERE grant_id IN (SELECT grant_id FROM revoke_queue WHERE due_step<=?)", (step,))
    w.execute("DELETE FROM revoke_queue WHERE due_step<=?", (step,))
    w.commit()

def read(r, t, authoritative=False):
    pred = "g.revoked=0" if authoritative else "g.revoked_visible=0"
    return r.execute(f"""SELECT s.payload FROM slots s JOIN grants g ON g.target_slot=s.slot AND g.target_instance=s.instance AND g.target_generation=s.generation WHERE s.slot=1 AND g.subject='S1' AND g.binding='object_ref' AND s.instance=1 AND s.generation=7 AND g.lease_until>? AND {pred} ORDER BY g.grant_id DESC LIMIT 1""", (t,)).fetchone()

def observe(w, t):
    slot = w.execute("SELECT payload,instance,generation FROM slots WHERE slot=1").fetchone()
    valid = slot == ("A",1,7) and w.execute("SELECT 1 FROM grants WHERE subject='S1' AND binding='object_ref' AND target_instance=1 AND target_generation=7 AND target_slot=1 AND lease_until>? AND revoked=0", (t,)).fetchone() is not None
    return slot, valid

def trial(r, w, witness, path, s):
    sid, layer, category, kind, anchor, delta, cooperation, available = s
    reset(w); drain(w, 1)
    if anchor == 0: event(w, s, 0)
    drain(w, 1)
    ident_u, valid_u = observe(witness, 1)
    got = read(r, 1, path == "auth_u_blind_consume")
    delivered = got[0] if got else None
    if anchor == 1: event(w, s, 1)
    wait = timeout = rejected_barrier = 0
    if path == "revalidate_u2_barrier" and delivered is not None:
        drain(w, 3)
        while w.execute("SELECT 1 FROM revoke_queue LIMIT 1").fetchone() and wait < 2:
            wait += 1; drain(w, 3 + wait)
        timeout = int(w.execute("SELECT 1 FROM revoke_queue LIMIT 1").fetchone() is not None)
        rejected_barrier = timeout
    t_u2 = 3 + wait
    if path != "revalidate_u2_barrier": drain(w, t_u2)
    ident_u2, valid_u2 = observe(witness, t_u2)
    revalidates = path.startswith("revalidate_")
    attempts = int(revalidates and delivered is not None)
    if delivered is None: allowed = False
    elif not revalidates: allowed = True
    elif not available or rejected_barrier: allowed = False
    else: allowed = read(r, t_u2, path == "revalidate_u2_auth_read") is not None
    if anchor == "u2": event(w, s, t_u2)
    t_effect = t_u2 + 1
    ident_effect, valid_effect = observe(witness, t_effect)
    revoked_effect = witness.execute("SELECT revoked FROM grants WHERE grant_id='G1'").fetchone()[0]
    if allowed: w.execute("INSERT INTO effects VALUES(?,?)", (t_effect, delivered))
    if anchor == "effect": event(w, s, t_effect)
    stale = int(allowed and not valid_effect)
    mismatch = int(stale and ident_effect != ("A",1,7))
    expired = int(stale and ident_effect == ("A",1,7) and not revoked_effect)
    rejected = int(delivered is not None and not allowed)
    blocked = int(attempts and not allowed and not timeout and available)
    post_u = int(kind == "revoke" and anchor in (1,"u2","effect"))
    post_u2 = int(anchor in ("u2","effect"))
    # Only after all evidence, finish cooperative propagation.
    step = t_effect
    limit = t_effect + 2 + delta + 2
    while w.execute("SELECT 1 FROM revoke_queue LIMIT 1").fetchone():
        step += 1; check(step <= limit, "cooperative queue did not converge"); drain(w, step)
    return {
      "case_id":f"{sid}:{path}","path":path,"scenario":sid,"category":category,"layer":layer,"event":kind,
      "t_e_step":anchor,"delta":delta,"wait_cap_k":2,"writer_cooperation":cooperation,"u2_available":available,
      "t_u":1,"t_u2_actual":t_u2,"t_effect":t_effect,"observed_identity_u":ident_u,"observed_identity_u2":ident_u2,
      "authoritative_valid_at_U":valid_u,"authoritative_valid_at_U2":valid_u2,"authoritative_valid_at_effect":valid_effect,
      "delivered_at_U":delivered,"payload_match":delivered=="A","wrong_delivery_at_U":int(delivered is not None and (not valid_u or delivered!="A")),
      "effect_executed":int(allowed),"consumed_stale":stale,"effect_after_revocation":int(allowed and revoked_effect),
      "identity_mismatch_effect":mismatch,"expired_effect":expired,"revalidation_attempts":attempts,"revalidation_blocked":blocked,
      "rejected_consume":rejected,"false_reject":int(rejected and valid_u2),"wait_steps":wait,"blocked_steps":wait+rejected_barrier,
      "barrier_timeout":timeout,"rejected_by_barrier":rejected_barrier,"post_u_revocation":post_u,"post_u2_revocation":post_u2,
      "queue_bypass":int(sid=="X06"),"revocation_never_visible":int(sid=="X06"),
      "revocation_lag_steps":(-1 if sid=="X06" else delta if kind=="revoke" else 0),"other_queue_converged":int(sid=="X05")}

def run():
    with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
        conns = setup(stack, Path(tmp)/"consume.sqlite")
        for scenario in SCENARIOS:
            for path in PATHS: yield trial(*conns, path, scenario)
