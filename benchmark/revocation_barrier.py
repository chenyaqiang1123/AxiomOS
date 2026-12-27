"""Deterministic revocation-barrier and authoritative-read experiment."""
from contextlib import ExitStack, closing
import json
from pathlib import Path
import sqlite3
import tempfile

PATHS = ("use_atomic", "barrier_partial", "barrier_full",
         "barrier_full_open", "auth_read", "auth_epoch")
CUTS = ("before_v", "after_v", "after_r", "after_u")
SCENARIOS = (
    ("S01", "H1/in_scope_visible", "none", "valid", 0, 4, "cooperative"),
    ("S02", "H1/in_scope_visible", "recreate", "valid", 0, 4, "cooperative"),
    ("S03", "H1/in_scope_visible", "rebind", "valid", 0, 4, "cooperative"),
    ("S04", "H1/in_scope_visible", "delete", "valid", 0, 4, "cooperative"),
    ("S05", "H1/in_scope_visible", "none", "expired", 0, 4, "cooperative"),
    ("S06", "H1/in_scope_visible", "none", "revoked", 0, 4, "cooperative"),
    ("S07", "H1/in_scope_visible", "none", "reissued", 0, 4, "cooperative"),
    ("S08", "H1/in_scope_delayed", "none", "revoked", 1, 4, "cooperative"),
    ("S09", "H1/in_scope_delayed", "none", "revoked", 2, 4, "cooperative"),
    ("S10", "H1/in_scope_delayed", "move", "revoked", 3, 4, "cooperative"),
    ("S11", "H2/boundary_cost", "none", "revoked", 3, 2, "cooperative"),
    ("X01", "H2/boundary_post_u", "none", "future_revoke", 1, 4, "cooperative"),
    ("X02", "H2/boundary_post_u", "none", "post_u_revoke", 0, 4, "cooperative"),
    ("X03", "H2/negative", "none", "revoked", 1, 4, "uncooperative"),
    ("X04", "H2/boundary_cost", "none", "other_revoke", 3, 2, "cooperative"),
    ("X05", "H2/out_of_scope", "rebind", "slot_only", 0, 4, "cooperative"),
    ("X06", "H2/out_of_scope", "reuse", "valid", 0, 4, "cooperative"),
)


def check(ok, message):
    if not ok:
        raise RuntimeError(message)


def setup(stack, path):
    conns = [stack.enter_context(closing(sqlite3.connect(
        path, isolation_level=None, timeout=1))) for _ in range(3)]
    reader, writer, witness = conns
    check(writer.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal",
          "WAL unavailable")
    writer.executescript("""
      CREATE TABLE slots(slot INTEGER PRIMARY KEY,payload TEXT,instance INTEGER,
        generation INTEGER,location INTEGER,refs INTEGER CHECK(refs>=0));
      CREATE TABLE grants(grant_id TEXT PRIMARY KEY,subject TEXT,target_instance INTEGER,
        target_generation INTEGER,target_slot INTEGER,lease_until INTEGER,
        revoked INTEGER,revoked_visible INTEGER,binding TEXT,
        rev_epoch INTEGER,visible_epoch INTEGER);
      CREATE TABLE revoke_queue(grant_id TEXT PRIMARY KEY,due_step INTEGER);
    """)
    witness.execute("PRAGMA query_only=ON")
    return reader, writer, witness


def reset(writer, sid):
    writer.executescript("BEGIN IMMEDIATE; DELETE FROM slots; DELETE FROM grants; DELETE FROM revoke_queue;")
    writer.execute("INSERT INTO slots VALUES(1,'A',1,7,0,0),(2,'X',9,3,0,0)")
    writer.execute("INSERT INTO grants VALUES('G1','S1',1,7,1,10,0,0,'object_ref',0,0)")
    if sid == "X04":
        writer.execute("INSERT INTO grants VALUES('G0','S0',9,3,2,10,0,0,'object_ref',0,0)")
    writer.commit()


def revoke(writer, grant_id, t, delta, cooperation):
    writer.execute("UPDATE grants SET revoked=1,rev_epoch=rev_epoch+1 WHERE grant_id=?", (grant_id,))
    if delta == 0:
        writer.execute("UPDATE grants SET revoked_visible=1,visible_epoch=rev_epoch WHERE grant_id=?", (grant_id,))
    elif cooperation == "cooperative":
        writer.execute("INSERT INTO revoke_queue VALUES(?,?)", (grant_id, t + delta))


def apply_event(writer, scenario, t):
    sid, _, identity, grant_event, delta, _, cooperation = scenario
    writer.execute("BEGIN IMMEDIATE")
    if identity == "move":
        writer.execute("UPDATE slots SET location=1 WHERE slot=1")
    elif identity == "recreate":
        writer.execute("DELETE FROM slots WHERE slot=1")
        writer.execute("INSERT INTO slots VALUES(1,'A',2,8,0,0)")
    elif identity == "rebind":
        writer.execute("UPDATE slots SET payload='B',instance=2,generation=8 WHERE slot=1")
    elif identity == "delete":
        writer.execute("DELETE FROM slots WHERE slot=1")
    elif identity == "reuse":
        writer.execute("UPDATE slots SET payload='B',instance=2,generation=7 WHERE slot=1")
    if grant_event == "expired":
        writer.execute("UPDATE grants SET lease_until=0 WHERE grant_id='G1'")
    elif grant_event in ("revoked", "future_revoke", "post_u_revoke"):
        revoke(writer, "G1", t, delta, cooperation)
    elif grant_event == "reissued":
        revoke(writer, "G1", t, 0, cooperation)
        writer.execute("INSERT INTO grants VALUES('G2','S1',1,7,1,20,0,0,'object_ref',0,0)")
    elif grant_event == "other_revoke":
        revoke(writer, "G0", t, delta, cooperation)
    elif grant_event == "slot_only":
        writer.execute("UPDATE grants SET binding='slot_only' WHERE grant_id='G1'")
    writer.commit()


def drain(writer, step):
    writer.execute("BEGIN IMMEDIATE")
    writer.execute("""UPDATE grants SET revoked_visible=1,visible_epoch=rev_epoch
      WHERE grant_id IN (SELECT grant_id FROM revoke_queue WHERE due_step<=?)""", (step,))
    writer.execute("DELETE FROM revoke_queue WHERE due_step<=?", (step,))
    writer.commit()


def u_read(reader, path, t_u):
    predicate = {
        "use_atomic": "g.revoked_visible=0",
        "barrier_partial": "g.revoked_visible=0",
        "barrier_full": "g.revoked_visible=0",
        "barrier_full_open": "g.revoked_visible=0",
        "auth_read": "g.revoked=0",
        "auth_epoch": "g.revoked_visible=0 AND g.rev_epoch=g.visible_epoch",
    }[path]
    return reader.execute(f"""SELECT s.payload FROM slots s JOIN grants g
      ON g.target_slot=s.slot AND (g.binding='slot_only' OR
      (g.target_instance=s.instance AND g.target_generation=s.generation))
      WHERE s.slot=1 AND g.subject='S1' AND (g.binding='slot_only' OR
      (s.instance=1 AND s.generation=7)) AND g.lease_until>? AND {predicate}
      ORDER BY g.grant_id DESC LIMIT 1""", (t_u,)).fetchone()


def observe(witness, t_u):
    slot = witness.execute(
        "SELECT payload,instance,generation,location FROM slots WHERE slot=1").fetchone()
    grants = witness.execute("""SELECT grant_id,subject,target_instance,target_generation,
      target_slot,lease_until,revoked,revoked_visible,binding,rev_epoch,visible_epoch
      FROM grants ORDER BY grant_id""").fetchall()
    valid = (slot is not None and tuple(slot[:3]) == ("A", 1, 7) and
             witness.execute("""SELECT 1 FROM grants WHERE subject='S1'
               AND binding='object_ref' AND target_instance=1 AND target_generation=7
               AND target_slot=1 AND lease_until>? AND revoked=0 LIMIT 1""",
               (t_u,)).fetchone() is not None)
    return slot, grants, valid


def trial(reader, writer, witness, path, scenario, cut):
    sid, category, identity, grant_event, delta, cap, cooperation = scenario
    reset(writer, sid)
    pre_u = cut != "after_u"
    post_scenario = sid in ("X01", "X02")
    if pre_u and not post_scenario:
        apply_event(writer, scenario, 1)
    t_pre = 1 if pre_u else 0
    wait = timeout = rejected = 0
    if path == "barrier_partial":
        drain(writer, t_pre)
    elif path in ("barrier_full", "barrier_full_open"):
        while writer.execute("SELECT 1 FROM revoke_queue LIMIT 1").fetchone() and wait < cap:
            wait += 1
            drain(writer, t_pre + wait)
        timeout = int(writer.execute("SELECT 1 FROM revoke_queue LIMIT 1").fetchone() is not None)
        rejected = int(timeout and path == "barrier_full")
    t_u = t_pre + wait
    slot, grants, authoritative = observe(witness, t_u)
    row = None if rejected else u_read(reader, path, t_u)
    delivered = row[0] if row else None
    if post_scenario:
        apply_event(writer, scenario, t_u + 1)
    elif not pre_u:
        apply_event(writer, scenario, 1)
    post_u_revocation = int(post_scenario)
    post_u_wrong = int(sid == "X02" and delivered is not None)
    bypass = int(sid == "X03")
    never_visible = int(sid == "X03")
    other_converged = 0
    # Finish propagation only after all U-point evidence has been recorded.
    step = t_u
    limit = t_u + cap + delta + 2
    while writer.execute("SELECT 1 FROM revoke_queue LIMIT 1").fetchone():
        step += 1
        check(step <= limit, "cooperative queue did not converge")
        drain(writer, step)
    if sid == "X04":
        other_converged = 1
    mismatch = slot is None or tuple(slot[:3]) != ("A", 1, 7)
    wrong = delivered is not None and (not authoritative or delivered != "A")
    lag = -1 if never_visible else (delta if grant_event in
        ("revoked", "future_revoke", "post_u_revoke") else 0)
    return {
        "case_id": f"{sid}:{path}:{cut}", "path": path, "scenario": sid,
        "category": category, "identity_event": identity, "grant_event": grant_event,
        "delta": delta, "wait_cap_k": cap, "writer_cooperation": cooperation,
        "cut": cut, "t_u": t_u, "observed_identity": slot, "observed_grant": grants,
        "authoritative_valid": authoritative, "delivered": delivered,
        "payload_match": delivered == "A", "wrong": wrong,
        "rejected_valid": authoritative and delivered is None, "missing": slot is None,
        "revoked_delivery": wrong and not mismatch and grant_event in ("revoked",),
        "expired_delivery": wrong and not mismatch and grant_event == "expired",
        "identity_mismatch_delivery": delivered is not None and mismatch,
        "barrier_wait_steps": wait, "blocked_steps": wait + rejected,
        "barrier_timeout": timeout, "rejected_by_barrier": rejected,
        "queue_bypass": bypass, "revocation_never_visible": never_visible,
        "revocation_lag_steps": lag, "other_queue_converged": other_converged,
        "post_u_revocation": post_u_revocation, "post_u_wrong": post_u_wrong,
        "refs_leak": 0,
    }


def run():
    with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
        conns = setup(stack, Path(tmp) / "revocation.sqlite")
        for path in PATHS:
            for scenario in SCENARIOS:
                for cut in CUTS:
                    yield trial(*conns, path, scenario, cut)


if __name__ == "__main__":
    rows = list(run())
    check(len(rows) == 408, "incomplete sweep")
    for item in rows:
        print(json.dumps(item, sort_keys=True, separators=(",", ":")))
