"""Pin + revalidation fault-composition deterministic SQLite model.

Derives exact rows for the preregistered pin-revalidate design.
Backbone = consume_revalidation (U->U2->effect), pin grafted at U (reserve + cooperative
identity-write deferral + conditional release). Cuts control event timing.
"""
from contextlib import ExitStack, closing
import json
from pathlib import Path
import sqlite3
import tempfile
import os

# ---- paths: (U predicate, U2 predicate, pin) ----
# U/U2 predicate: none|visible|auth|barrier ; barrier = drain queue (cap K) then visible
PATHS = {
    "no_pin":                ("visible", "none",    False),
    "no_pin_auth_u":         ("auth",    "none",    False),
    "no_pin_u2_visible":     ("visible", "visible", False),
    "no_pin_u2_auth":        ("visible", "auth",    False),
    "pin_visible":           ("visible", "none",    True),
    "pin_u2_visible":        ("visible", "visible", True),
    "pin_revalidate_u2_auth":("auth",    "auth",    True),
    "pin_revalidate_u2_barrier": ("barrier", "barrier", True),
    "pin_auth_u":             ("auth",    "none",    True),
}
CUTS = ("before_v", "after_v", "after_u")

# 12 scenarios: (sid, layer, identity, grant, delta, coop, reader, u2_available)
# grant: none|revoke|expire|other_revoke ; H2 anchors handled specially.
SCEN = {
 "S01":("H1","none","none",0,"cooperative","normal",1,"object_ref"),
 "S02":("H1","move","valid",0,"cooperative","normal",1,"object_ref"),     # cooperative identity write -> deferred
 "S03":("H1","delete","valid",0,"cooperative","normal",1,"object_ref"),   # cooperative identity write -> deferred
 "S04":("H1","none","revoke",1,"cooperative","normal",1,"object_ref"),    # delayed revocation (R10/R8 target)
 "S05":("H1","none","revoke",3,"cooperative","normal",1,"object_ref"),    # large-delta delayed revocation (barrier cost)
 "S06":("H1","none","expire",0,"cooperative","normal",1,"object_ref"),
 "X01":("H2","none","revoke",0,"cooperative","normal",1,"object_ref"),   # revoke after U2 (TOCTOU)
 "X02":("H2","none","revoke",0,"cooperative","normal",1,"object_ref"),   # revoke after effect
 "X03":("H2","rebind","none",0,"uncooperative","normal",1,"object_ref"),# rebind after U, bypasses deferral
 "X04":("H2","none","none",0,"cooperative","normal",0,"object_ref"),     # U2 unavailable
 "X05":("H2","none","other_revoke",5,"cooperative","normal",1,"object_ref"),
 "X06":("H2","none","revoke",1,"uncooperative","normal",1,"object_ref"), # uncoop bypass
 "C01":("H2","move","none",0,"cooperative","crash",1,"object_ref"),
 "C02":("H2","rebind","none",0,"uncooperative","normal",1,"slot_only"),
}
MPATHS = ("pin_revalidate_u2_auth", "pin_revalidate_u2_barrier", "pin_auth_u", "pin_visible", "no_pin_u2_auth")
MSCEN = ("S01", "S04", "S05", "X01", "X03", "X06", "C01", "C02")
IDENTITY={"move","rebind","recreate","reuse","delete"}
K_BARRIER=2  # complete-barrier wait cap at U and U2

def check(ok,m):
    if not ok: raise RuntimeError(m)

def setup(stack,path):
    cs=[stack.enter_context(closing(sqlite3.connect(path,isolation_level=None,timeout=1))) for _ in range(3)]
    r,w,x=cs; check(w.execute("PRAGMA journal_mode=WAL").fetchone()[0]=="wal","WAL unavailable")
    w.executescript("""CREATE TABLE slots(slot INTEGER PRIMARY KEY,payload TEXT,instance INTEGER,generation INTEGER,location INTEGER,refs INTEGER CHECK(refs>=0));
    CREATE TABLE grants(grant_id TEXT PRIMARY KEY,subject TEXT,target_instance INTEGER,target_generation INTEGER,target_slot INTEGER,lease_until INTEGER,revoked INTEGER,revoked_visible INTEGER,binding TEXT,rev_epoch INTEGER,visible_epoch INTEGER);
    CREATE TABLE revoke_queue(grant_id TEXT PRIMARY KEY,due_step INTEGER); CREATE TABLE revocation_trace(grant_id TEXT PRIMARY KEY,revoked_step INTEGER,visible_step INTEGER); CREATE TABLE reader_state(session TEXT PRIMARY KEY,done INTEGER); CREATE TABLE effects(step INTEGER PRIMARY KEY,payload TEXT);""")
    x.execute("PRAGMA query_only=ON"); return r,w,x

def reset(w,sid):
    w.executescript("BEGIN IMMEDIATE; DELETE FROM effects; DELETE FROM reader_state; DELETE FROM revocation_trace; DELETE FROM revoke_queue; DELETE FROM grants; DELETE FROM slots;")
    w.execute("INSERT INTO slots VALUES(1,'A',1,7,0,0),(2,'X',9,3,0,0)")
    w.execute("INSERT INTO grants VALUES('G1','S1',1,7,1,10,0,0,'object_ref',0,0)")
    if sid in ("X05",): w.execute("INSERT INTO grants VALUES('G0','S0',9,3,2,10,0,0,'object_ref',0,0)")
    w.commit()

def revoke(w,gid,t,d,coop,trace=True):
    w.execute("UPDATE grants SET revoked=1,rev_epoch=rev_epoch+1 WHERE grant_id=?",(gid,))
    if trace: w.execute("INSERT OR REPLACE INTO revocation_trace VALUES(?,?,NULL)",(gid,t))
    if d==0:
        w.execute("UPDATE grants SET revoked_visible=1,visible_epoch=rev_epoch WHERE grant_id=?",(gid,))
        if trace: w.execute("UPDATE revocation_trace SET visible_step=? WHERE grant_id=?",(t,gid))
    elif coop=="cooperative":
        w.execute("INSERT INTO revoke_queue VALUES(?,?)",(gid,t+d))

def apply_identity(w,s):
    identity,coop=s[1],s[4]
    row=w.execute("SELECT refs FROM slots WHERE slot=1").fetchone()
    blocked=identity in IDENTITY and coop=="cooperative" and row and row[0]>0
    if not blocked:
        if identity=="move": w.execute("UPDATE slots SET location=1 WHERE slot=1")
        elif identity=="rebind": w.execute("UPDATE slots SET payload='B',instance=2,generation=8 WHERE slot=1")
    return not blocked

def apply_event(w,s,t):
    identity,grant,delta,coop=s[1],s[2],s[3],s[4]
    w.execute("BEGIN IMMEDIATE")
    if s[7] == "slot_only":
        w.execute("UPDATE grants SET binding='slot_only' WHERE grant_id='G1'")
    applied=apply_identity(w,s)
    if s[7] == "slot_only": applied=False
    if grant=="revoke": revoke(w,"G1",t,delta,coop)
    elif grant=="expire": w.execute("UPDATE grants SET lease_until=0 WHERE grant_id='G1'")
    elif grant=="other_revoke": revoke(w,"G0",t,delta,coop)
    w.commit(); return applied

def drain(w,step):
    w.execute("BEGIN IMMEDIATE")
    w.execute("UPDATE revocation_trace SET visible_step=? WHERE visible_step IS NULL AND grant_id IN (SELECT grant_id FROM revoke_queue WHERE due_step<=?)",(step,step))
    w.execute("UPDATE grants SET revoked_visible=1,visible_epoch=rev_epoch WHERE grant_id IN (SELECT grant_id FROM revoke_queue WHERE due_step<=?)",(step,))
    w.execute("DELETE FROM revoke_queue WHERE due_step<=?",(step,)); w.commit()

def observe(x,t):
    slot=x.execute("SELECT payload,instance,generation FROM slots WHERE slot=1").fetchone()
    valid=slot is not None and slot==("A",1,7) and x.execute("SELECT 1 FROM grants WHERE subject='S1' AND binding='object_ref' AND target_instance=1 AND target_generation=7 AND target_slot=1 AND lease_until>? AND revoked=0",(t,)).fetchone() is not None
    return slot,valid

def u_read(r,path,t,pred,pinned=False):
    # pred: visible|auth|barrier ; barrier handled by caller (wait then visible)
    refs="AND s.refs>=1" if pinned else ""
    if pred=="auth": p="g.revoked=0"
    elif pred=="visible": p="g.revoked_visible=0"
    else: p="g.revoked_visible=0"
    return r.execute(f"""SELECT s.payload FROM slots s JOIN grants g ON g.target_slot=s.slot AND g.target_instance=s.instance AND g.target_generation=s.generation WHERE s.slot=1 AND s.instance=1 AND s.generation=7 {refs} AND g.subject='S1' AND g.binding='object_ref' AND g.lease_until>? AND {p} ORDER BY g.grant_id DESC LIMIT 1""",(t,)).fetchone()

def barrier_wait(w,path,K):
    # complete barrier at U: wait up to K steps for queue; cap then fail-closed
    wait=0
    while w.execute("SELECT 1 FROM revoke_queue LIMIT 1").fetchone() and wait<K:
        wait+=1; drain(w,1+wait)
    still=int(w.execute("SELECT 1 FROM revoke_queue LIMIT 1").fetchone() is not None)
    return wait,still

def trial(r,w,x,path,sid,scen,cut):
    layer,identity,grant,delta,coop,reader,avail=scen[:7]
    binding=scen[7]
    reset(w,sid)
    pinned = PATHS[path][2]
    upred,u2pred,_ = PATHS[path]
    deferred=0; starve=0
    has_event = (identity in IDENTITY or grant in ("revoke","expire","other_revoke"))
    cut_placed = sid in ("S02","S03","S04","S05","S06","C01","C02")
    applied = not has_event
    # before_v: event at step 1 before reserve
    if cut=="before_v" and cut_placed and has_event:
        applied = apply_event(w,scen,1)
    held = False
    if pinned:
        r.execute("BEGIN IMMEDIATE"); r.execute("INSERT INTO reader_state VALUES('R1',0)")
        held=r.execute("UPDATE slots SET refs=refs+1 WHERE slot=1 AND instance=1 AND generation=7 AND payload='A'").rowcount==1; r.commit()
    # after_v: event at step 1 after reserve; pin deferral active, measure deferred
    if cut=="after_v" and cut_placed and has_event:
        applied = apply_event(w,scen,1)
        deferred = int(not applied and identity in IDENTITY and coop=="cooperative" and held)
    # U read (with barrier wait if pred barrier)
    t_u=0 if cut=="after_u" else 1
    wait_u=timeout_u=0
    if upred=="barrier":
        wait_u,still=barrier_wait(w,path,K_BARRIER); t_u=1+wait_u; timeout_u=still
    delivered=None
    if upred=="barrier" and timeout_u:
        delivered=None  # fail closed
    else:
        row=u_read(r,path,t_u,upred,pinned); delivered=row[0] if row else None
    slot_u,valid_at_U=observe(x,t_u)
    wrong_at_U = delivered is not None and (not valid_at_U or delivered!="A")
    # after_u: event at step 1 after the U read (post-U causal boundary)
    if cut=="after_u" and cut_placed and has_event:
        applied = apply_event(w,scen,1)
    # H2 anchored post-U events: X03 (rebind after U), X05 (unrelated G0), X06 (uncoop bypass) at step 1
    if sid in ("X03","X05","X06"):
        apply_event(w,scen,1)
    # U2 recheck
    t_u2 = t_u+2
    wait_u2=timeout_u2=0
    attempts_u2 = int(u2pred!="none" and delivered is not None)
    allowed=True
    if u2pred=="none":
        allowed = delivered is not None
    elif u2pred=="visible" or u2pred=="auth":
        if not avail: allowed=False
        else:
            p = "g.revoked=0" if u2pred=="auth" else "g.revoked_visible=0"
            row2=r.execute(f"""SELECT s.payload FROM slots s JOIN grants g ON g.target_slot=s.slot AND g.target_instance=s.instance AND g.target_generation=s.generation WHERE s.slot=1 AND s.instance=1 AND s.generation=7 {('AND s.refs>=1' if pinned else '')} AND g.subject='S1' AND g.binding='object_ref' AND g.lease_until>? AND {p} ORDER BY g.grant_id DESC LIMIT 1""",(t_u2,)).fetchone()
            allowed = row2 is not None
    elif u2pred=="barrier":
        drain(w,t_u2); wait_u2,still_u2 = barrier_wait(w,path,K_BARRIER); t_u2=t_u2+wait_u2; timeout_u2=still_u2
        if not avail: allowed=False
        elif still_u2: allowed=False  # fail closed on timeout
        else:
            row2=u_read(r,path,t_u2,"visible",pinned); allowed = row2 is not None
    # H2 anchored: X01 revoke after U2 decision (TOCTOU, before effect witness)
    if sid=="X01" and allowed: revoke(w,"G1",t_u2,0,coop)
    # effect
    t_effect=t_u2+1
    _,valid_effect=observe(x,t_effect)
    revoked_effect=x.execute("SELECT revoked FROM grants WHERE grant_id='G1'").fetchone()[0]
    if allowed: w.execute("INSERT INTO effects VALUES(?,?)",(t_effect,delivered))
    consumed_stale=int(allowed and not valid_effect)
    effect_after_rev=int(allowed and revoked_effect==1)
    # X02 revoke happens after the effect witness (correctly irrelevant)
    if sid=="X02": revoke(w,"G1",t_effect+1,0,coop)
    # release
    if reader=="normal": w.execute("UPDATE reader_state SET done=1 WHERE session='R1'")
    release_rejected=0; cross=0
    release_attempted=int(held and reader=="normal")
    unreleased_on_crash=int(held and reader=="crash")
    if held and reader=="normal":
        before=w.execute("SELECT instance,generation FROM slots WHERE slot=1").fetchone()
        current_binding=w.execute("SELECT binding FROM grants WHERE grant_id='G1'").fetchone()[0]
        incarnation="" if current_binding=="slot_only" else "AND instance=1 AND generation=7"
        released=r.execute(f"UPDATE slots SET refs=refs-1 WHERE slot=1 {incarnation} AND refs>0 AND EXISTS(SELECT 1 FROM reader_state WHERE session='R1' AND done=1)").rowcount
        release_rejected=int(not released); cross=int(bool(released and before!=(1,7)))
    if deferred:
        for _ in range(K_BARRIER if reader!="normal" else 1):
            if apply_identity(w,scen): break
            starve+=1
    # convergence
    step=t_effect; limit=t_effect+delta+K_BARRIER+2
    while w.execute("SELECT 1 FROM revoke_queue LIMIT 1").fetchone():
        step+=1; check(step<=limit,"queue did not converge"); drain(w,step)
    g1=x.execute("SELECT revoked,revoked_visible FROM grants WHERE grant_id='G1'").fetchone()
    g1q=x.execute("SELECT 1 FROM revoke_queue WHERE grant_id='G1'").fetchone() is not None
    bypass=int(bool(g1 and g1[0] and not g1[1] and not g1q))
    lag=-1 if bypass else 0
    refs=x.execute("SELECT COALESCE(SUM(refs),0) FROM slots").fetchone()[0]
    pending=int(held and reader=="crash" and identity in IDENTITY and coop=="cooperative" and not applied)
    rejected=int(delivered is not None and not allowed)
    false_reject=int(rejected and valid_at_U and (x.execute("SELECT 1 FROM grants WHERE subject='S1' AND revoked=0 AND lease_until>?",(t_u2,)).fetchone() is not None))
    blocked=int(attempts_u2 and not allowed and not timeout_u2 and avail)
    post_u=int(grant=="revoke" and cut=="after_u" and sid not in ("X01","X02"))
    post_wrong=int(post_u and delivered is not None and not valid_effect and allowed)
    return {
      "case_id":f"{sid}:{path}:{cut}","path":path,"scenario":sid,"layer":layer,"cut":cut,
      "identity_event":identity,"grant_event":grant,"delta":delta,"writer_cooperation":coop,"reader_behavior":reader,
      "t_u":t_u,"t_u2_actual":t_u2,"t_effect":t_effect,"u2_available":avail,
      "authoritative_valid_at_U":valid_at_U,"delivered":delivered,"payload_match":delivered=="A",
      "wrong_delivery_at_U":int(wrong_at_U),"rejected_valid":int(valid_at_U and delivered is None),
      "deferred_writes":deferred,"release_rejected":release_rejected,"cross_incarnation_release":cross,
      "refs_leak":refs,"hold_steps":(1 if held and reader=="normal" else 0),"starvation_steps":starve,
      "u2_attempts":attempts_u2,"effect_executed":int(allowed),"consumed_stale":consumed_stale,
      "effect_after_revocation":effect_after_rev,"revalidation_blocked":blocked,"false_reject":false_reject,
      "u2_wait_steps":wait_u2,"u2_timeout":timeout_u2,"barrier_timeout_total":timeout_u+timeout_u2,
      "queue_bypass":bypass,"revocation_never_visible":bypass,"revocation_lag_steps":lag,
      "post_u_revocation":post_u,"post_u_wrong":post_wrong,
      "binding":binding,"crash_reader":int(reader=="crash"),
      "release_attempted":release_attempted,"unreleased_on_crash":unreleased_on_crash,
      "unapplied_writes":pending,
    }

def run_all():
    with tempfile.TemporaryDirectory(dir=os.environ.get("SCRATCH_DIR","/tmp")) as tmp,ExitStack() as stack:
        cs=setup(stack,Path(tmp)/"pr.sqlite")
        for path in PATHS:
            for sid in SCEN:
                for cut in CUTS:
                    yield trial(*cs,path,sid,SCEN[sid],cut)

def run_matrix():
    with tempfile.TemporaryDirectory(dir=os.environ.get("SCRATCH_DIR","/tmp")) as tmp,ExitStack() as stack:
        cs=setup(stack,Path(tmp)/"pr.sqlite")
        for path in MPATHS:
            for sid in MSCEN:
                for cut in CUTS:
                    yield trial(*cs,path,sid,SCEN[sid],cut)

# Compatibility with the neighboring benchmark modules' generator convention.
run = run_all

if __name__=="__main__":
    rows=list(run_all()); print("ROWS",len(rows))
    by={}
    for row in rows:
        key=(row["path"],row["scenario"])
        d=by.setdefault(key,[]); d.append(row)
    # print compact aggregates per (path,scenario) across cuts
    for path in PATHS:
        for sid in SCEN:
            rs=by[(path,sid)]
            wU=sum(r["wrong_delivery_at_U"] for r in rs)
            cs=sum(r["consumed_stale"] for r in rs)
            fr=sum(r["false_reject"] for r in rs)
            rb=sum(r["revalidation_blocked"] for r in rs)
            leak=max(r["refs_leak"] for r in rs)
            rr=sum(r["release_rejected"] for r in rs)
            star=sum(r["starvation_steps"] for r in rs)
            wait=sum(r["u2_wait_steps"]+r["barrier_timeout_total"] for r in rs)
            postu=sum(r["post_u_wrong"] for r in rs)
            print(f"{path:26s} {sid:4s} wU={wU} stale={cs} fr={fr} blk={rb} leak={leak} rr={rr} star={star} wait={wait} postU={postu}")
