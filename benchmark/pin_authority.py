"""Deterministic conditional-pin plus authoritative-read/barrier experiment."""
from contextlib import ExitStack, closing
import json
from pathlib import Path
import sqlite3
import tempfile

PATHS=("pin_auto","pin_atomic_visible","pin_atomic_auth","pin_atomic_barrier","use_atomic_auth")
CUTS=("before_v","after_v","after_r","after_u")
SCENARIOS=(
 ("S01","in_scope_visible","none","valid",0,4,"cooperative","normal","object_ref"),
 ("S02","in_scope_visible","move","valid",0,4,"cooperative","normal","object_ref"),
 ("S03","in_scope_visible","delete","valid",0,4,"cooperative","normal","object_ref"),
 ("S04","in_scope_visible","rebind","valid",0,4,"cooperative","normal","object_ref"),
 ("S05","in_scope_visible","recreate","valid",0,4,"cooperative","normal","object_ref"),
 ("S06","in_scope_visible","none","expired",0,4,"cooperative","normal","object_ref"),
 ("S07","in_scope_visible","none","revoked",0,4,"cooperative","normal","object_ref"),
 ("S08","in_scope_delayed","none","revoked",1,4,"cooperative","normal","object_ref"),
 ("S09","in_scope_delayed","none","revoked",2,4,"cooperative","normal","object_ref"),
 ("S10","in_scope_delayed","move","revoked",3,4,"cooperative","normal","object_ref"),
 ("S11","in_scope_visible","none","reissued",0,4,"cooperative","normal","object_ref"),
 ("N01","negative","rebind","valid",0,4,"uncooperative","normal","object_ref"),
 ("N02","negative","delete","valid",0,4,"cooperative","crash_never_release","object_ref"),
 ("N03","negative","rebind","revoked",0,4,"uncooperative","crash_never_release","object_ref"),
 ("N04","negative","none","revoked",1,4,"cooperative","crash_never_release","object_ref"),
 ("X01","out_of_scope","reuse","valid",0,4,"cooperative","normal","object_ref"),
 ("X02","out_of_scope","rebind","slot_only",0,4,"cooperative","normal","slot_only"),
 ("X03","boundary_cost","none","other_revoke",3,2,"cooperative","normal","object_ref"),
 ("X04","boundary_post_u","none","future_revoke",1,4,"cooperative","normal","object_ref"),
 ("X05","boundary_negative","none","revoked",1,4,"uncooperative","normal","object_ref"),
)
IDENTITY={"move","delete","rebind","recreate","reuse"}
def check(ok,msg):
    if not ok: raise RuntimeError(msg)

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
    if sid=="X03": w.execute("INSERT INTO grants VALUES('G0','S0',9,3,2,10,0,0,'object_ref',0,0)")
    w.commit()
def reserve(r):
    r.execute("BEGIN IMMEDIATE"); r.execute("INSERT INTO reader_state VALUES('R1',0)")
    held=r.execute("UPDATE slots SET refs=refs+1 WHERE slot=1 AND instance=1 AND generation=7 AND payload='A'").rowcount==1; r.commit(); return held
def revoke(w,gid,t,d,coop):
    w.execute("UPDATE grants SET revoked=1,rev_epoch=rev_epoch+1 WHERE grant_id=?",(gid,))
    w.execute("INSERT OR REPLACE INTO revocation_trace VALUES(?,?,NULL)",(gid,t))
    if d==0:
        w.execute("UPDATE grants SET revoked_visible=1,visible_epoch=rev_epoch WHERE grant_id=?",(gid,))
        w.execute("UPDATE revocation_trace SET visible_step=? WHERE grant_id=?",(t,gid))
    elif coop=="cooperative": w.execute("INSERT INTO revoke_queue VALUES(?,?)",(gid,t+d))
def apply_identity(w,s):
    identity,coop=s[2],s[6]; row=w.execute("SELECT refs FROM slots WHERE slot=1").fetchone()
    blocked=identity in IDENTITY and coop=="cooperative" and row and row[0]>0
    if not blocked:
        if identity=="move": w.execute("UPDATE slots SET location=1 WHERE slot=1")
        elif identity=="delete": w.execute("DELETE FROM slots WHERE slot=1")
        elif identity=="rebind": w.execute("UPDATE slots SET payload='B',instance=2,generation=8 WHERE slot=1")
        elif identity=="recreate": w.execute("DELETE FROM slots WHERE slot=1"); w.execute("INSERT INTO slots VALUES(1,'A',2,8,0,0)")
        elif identity=="reuse": w.execute("UPDATE slots SET payload='B',instance=2,generation=7 WHERE slot=1")
    return not blocked
def apply_event(w,s,t):
    w.execute("BEGIN IMMEDIATE"); applied=apply_identity(w,s); grant,delta,coop=s[3],s[4],s[6]
    if grant=="expired": w.execute("UPDATE grants SET lease_until=0 WHERE grant_id='G1'")
    elif grant in ("revoked","future_revoke"): revoke(w,"G1",t,delta,coop)
    elif grant=="reissued": revoke(w,"G1",t,0,coop); w.execute("INSERT INTO grants VALUES('G2','S1',1,7,1,20,0,0,'object_ref',0,0)")
    elif grant=="other_revoke": revoke(w,"G0",t,delta,coop)
    elif grant=="slot_only": w.execute("UPDATE grants SET binding='slot_only' WHERE grant_id='G1'")
    w.commit(); return applied
def retry_identity(w,s):
    w.execute("BEGIN IMMEDIATE"); ok=apply_identity(w,s); w.commit(); return ok
def drain(w,step):
    w.execute("BEGIN IMMEDIATE"); w.execute("UPDATE revocation_trace SET visible_step=? WHERE visible_step IS NULL AND grant_id IN (SELECT grant_id FROM revoke_queue WHERE due_step<=?)",(step,step)); w.execute("UPDATE grants SET revoked_visible=1,visible_epoch=rev_epoch WHERE grant_id IN (SELECT grant_id FROM revoke_queue WHERE due_step<=?)",(step,)); w.execute("DELETE FROM revoke_queue WHERE due_step<=?",(step,)); w.commit()
def observe(x,t):
    slot=x.execute("SELECT payload,instance,generation,location,refs FROM slots WHERE slot=1").fetchone()
    grants=x.execute("SELECT grant_id,target_instance,target_generation,target_slot,lease_until,revoked,revoked_visible,binding,rev_epoch,visible_epoch FROM grants ORDER BY grant_id").fetchall()
    valid=slot is not None and tuple(slot[:3])==("A",1,7) and x.execute("SELECT 1 FROM grants WHERE subject='S1' AND binding='object_ref' AND target_instance=1 AND target_generation=7 AND target_slot=1 AND lease_until>? AND revoked=0",(t,)).fetchone() is not None
    return slot,grants,valid
def u_read(r,path,t):
    refs="" if path=="use_atomic_auth" else "AND s.refs>=1"; pred="g.revoked_visible=0" if path in ("pin_atomic_visible","pin_atomic_barrier") else "g.revoked=0"
    return r.execute(f"""SELECT s.payload FROM slots s JOIN grants g ON g.target_slot=s.slot AND g.target_instance=s.instance AND g.target_generation=s.generation WHERE s.slot=1 AND s.instance=1 AND s.generation=7 {refs} AND g.subject='S1' AND g.binding='object_ref' AND g.lease_until>? AND {pred} ORDER BY g.grant_id DESC LIMIT 1""",(t,)).fetchone()

def trial(r,w,x,path,s,cut):
    sid=s[0]; reset(w,sid); pinned=path!="use_atomic_auth"; deferred=starve=0; applied=s[2] not in IDENTITY
    if cut=="before_v" and sid!="X04": applied=apply_event(w,s,1)
    held=reserve(r) if pinned else False
    if cut in ("after_v","after_r") and sid!="X04": applied=apply_event(w,s,1); deferred=int(not applied)
    tpre=1 if cut!="after_u" else 0; wait=timeout=rejected=0
    if path=="pin_atomic_barrier":
        while w.execute("SELECT 1 FROM revoke_queue LIMIT 1").fetchone() and wait<s[5]: wait+=1; drain(w,tpre+wait)
        timeout=int(w.execute("SELECT 1 FROM revoke_queue LIMIT 1").fetchone() is not None); rejected=timeout
    tu=tpre+wait; slot,grants,valid=observe(x,tu)
    if rejected or (pinned and not held): delivered=None; selects=0
    elif path=="pin_auto": row=r.execute("SELECT payload FROM slots WHERE slot=1").fetchone(); delivered=row[0] if row else None; selects=0
    else: row=u_read(r,path,tu); delivered=row[0] if row else None; selects=1
    attempted=int((held or not pinned) and not rejected)
    if s[7]=="normal": w.execute("UPDATE reader_state SET done=1 WHERE session='R1'")
    effect_step=tu+2
    if sid=="X04": apply_event(w,s,tu+1)
    if delivered is not None: w.execute("INSERT INTO effects VALUES(?,?)",(effect_step,delivered))
    _,_,valid2=observe(x,effect_step); effect=x.execute("SELECT payload FROM effects WHERE step=?",(effect_step,)).fetchone()
    if cut=="after_u" and sid!="X04": applied=apply_event(w,s,1); deferred=int(not applied)
    release_rejected=cross=0
    if held and s[7]=="normal":
        before=w.execute("SELECT instance,generation FROM slots WHERE slot=1").fetchone()
        if path=="pin_auto": released=r.execute("UPDATE slots SET refs=refs-1 WHERE slot=1").rowcount; cross=int(bool(released and before!=(1,7)))
        else: released=r.execute("UPDATE slots SET refs=refs-1 WHERE slot=1 AND instance=1 AND generation=7 AND refs>0 AND EXISTS(SELECT 1 FROM reader_state WHERE session='R1' AND done=1)").rowcount; release_rejected=int(not released)
    if deferred:
        for _ in range(s[5] if s[7]!="normal" else 1):
            if retry_identity(w,s): applied=True; break
            starve+=1
    postrev=int(sid=="X04" and x.execute("SELECT revoked FROM grants WHERE grant_id='G1'").fetchone()[0])
    postwrong=int(postrev and effect is not None and (not valid2 or effect[0]!="A"))
    step=tu; limit=tu+s[5]+s[4]+2
    while w.execute("SELECT 1 FROM revoke_queue LIMIT 1").fetchone(): step+=1; check(step<=limit,"queue did not converge"); drain(w,step)
    g1=x.execute("SELECT revoked,revoked_visible FROM grants WHERE grant_id='G1'").fetchone()
    g1_queued=x.execute("SELECT 1 FROM revoke_queue WHERE grant_id='G1'").fetchone() is not None
    bypass=int(bool(g1 and g1[0] and not g1[1] and not g1_queued)); never=bypass
    trace=x.execute("SELECT revoked_step,visible_step FROM revocation_trace WHERE grant_id='G1'").fetchone()
    lag=-1 if never else (trace[1]-trace[0] if trace and trace[1] is not None else 0)
    other=x.execute("SELECT g.revoked,g.revoked_visible,q.grant_id FROM grants g LEFT JOIN revoke_queue q ON q.grant_id=g.grant_id WHERE g.grant_id='G0'").fetchone()
    other_converged=int(bool(other and other[0] and other[1] and other[2] is None))
    refs=x.execute("SELECT COALESCE(SUM(refs),0) FROM slots").fetchone()[0]; mismatch=slot is None or tuple(slot[:3])!=("A",1,7); wrong=delivered is not None and (not valid or delivered!="A")
    return {"case_id":f"{sid}:{path}:{cut}","path":path,"scenario":sid,"category":s[1],"identity_event":s[2],"grant_event":s[3],"delta":s[4],"wait_cap_k":s[5],"writer_cooperation":s[6],"reader_behavior":s[7],"binding":s[8],"cut":cut,"t_u":tu,"observed_identity":slot,"observed_grant":grants,"authoritative_valid":valid,"read_attempted":bool(attempted),"delivered":delivered,"payload_match":delivered=="A","wrong":wrong,"rejected_valid":valid and delivered is None,"missing":slot is None,"revoked_delivery":wrong and not mismatch and s[3] in ("revoked","future_revoke"),"expired_delivery":wrong and not mismatch and s[3]=="expired","identity_mismatch_delivery":delivered is not None and mismatch,"deferred_writes":deferred,"release_rejected":release_rejected,"reader_done":int(s[7]=="normal"),"cross_incarnation_release":cross,"refs_leak":refs,"hold_steps":(1 if held and s[7]=="normal" else s[5] if held else 0),"starvation_steps":starve,"unapplied_write":int(s[2] in IDENTITY and not applied),"barrier_wait_steps":wait,"blocked_steps":wait+rejected,"barrier_timeout":timeout,"rejected_by_barrier":rejected,"queue_bypass":bypass,"revocation_never_visible":never,"revocation_lag_steps":lag,"other_queue_converged":other_converged,"post_u_revocation":postrev,"post_u_wrong":postwrong,"guard_selects":selects}
def run():
    with tempfile.TemporaryDirectory() as tmp,ExitStack() as stack:
        cs=setup(stack,Path(tmp)/"pin-authority.sqlite")
        for p in PATHS:
            for s in SCENARIOS:
                for c in CUTS: yield trial(*cs,p,s,c)
if __name__=="__main__":
    rows=list(run()); check(len(rows)==400,"incomplete sweep")
    for row in rows: print(json.dumps(row,sort_keys=True,separators=(",",":")))
