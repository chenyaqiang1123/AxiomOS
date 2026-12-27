"""Deterministic authorization-lifetime x object-identity experiment."""
from contextlib import ExitStack, closing
import json
from pathlib import Path
import sqlite3
import tempfile

METHODS = ("once", "recheck", "snapshot", "pin", "use_atomic", "use_atomic_barrier")
CUTS = ("before_v", "after_v", "after_r", "after_u")
SCENARIOS = (
    ("S01", "baseline", "none", "valid", 0, "cooperative", "object_ref"),
    ("S02", "baseline", "move", "valid", 0, "cooperative", "object_ref"),
    ("S03", "in_scope", "recreate", "valid", 0, "cooperative", "object_ref"),
    ("S04", "in_scope", "rebind", "valid", 0, "cooperative", "object_ref"),
    ("S05", "in_scope", "delete", "valid", 0, "cooperative", "object_ref"),
    ("S06", "in_scope", "none", "expired", 0, "cooperative", "object_ref"),
    ("S07", "in_scope", "none", "revoked", 0, "cooperative", "object_ref"),
    ("S08", "in_scope", "none", "revoked", 1, "cooperative", "object_ref"),
    ("S09", "in_scope", "none", "revoked", 2, "cooperative", "object_ref"),
    ("S10", "in_scope", "recreate", "expired", 0, "cooperative", "object_ref"),
    ("S11", "in_scope", "none", "revoked", 0, "cooperative", "object_ref"),
    ("S12", "in_scope", "move", "reissued", 0, "cooperative", "object_ref"),
    ("X01", "out_of_scope", "reuse", "valid", 0, "cooperative", "object_ref"),
    ("X02", "out_of_scope", "rebind", "valid", 0, "cooperative", "slot_only"),
    ("X03", "out_of_scope", "rebind", "valid", 0, "uncooperative", "object_ref"),
)
IDENTITY_WRITES = {"move", "recreate", "rebind", "delete", "reuse"}


def check(ok, message):
    if not ok:
        raise RuntimeError(message)


def setup(stack, path):
    conns = [stack.enter_context(closing(sqlite3.connect(path, isolation_level=None,
             timeout=1))) for _ in range(3)]
    reader, writer, witness = conns
    check(writer.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal", "WAL unavailable")
    writer.executescript("""
      CREATE TABLE slots(slot INTEGER PRIMARY KEY,payload TEXT,instance INTEGER,
        generation INTEGER,location INTEGER,refs INTEGER CHECK(refs>=0));
      CREATE TABLE grants(grant_id TEXT PRIMARY KEY,subject TEXT,target_instance INTEGER,
        target_generation INTEGER,target_slot INTEGER,lease_until INTEGER,
        revoked INTEGER,revoked_visible INTEGER,binding TEXT);
      CREATE TABLE revoke_queue(grant_id TEXT PRIMARY KEY,due_step INTEGER);
    """)
    witness.execute("PRAGMA query_only=ON")
    return reader, writer, witness


def reset(writer):
    writer.executescript("BEGIN IMMEDIATE; DELETE FROM slots; DELETE FROM grants; DELETE FROM revoke_queue;")
    writer.execute("INSERT INTO slots VALUES(1,'A',1,7,0,0),(2,'X',9,3,0,0)")
    writer.execute("INSERT INTO grants VALUES('G1','S1',1,7,1,10,0,0,'object_ref')")
    writer.commit()


def guard(conn, visible=True, t=0):
    revoked = "revoked_visible" if visible else "revoked"
    return conn.execute(f"""SELECT s.payload FROM slots s JOIN grants g
      ON g.target_slot=s.slot AND (g.binding='slot_only' OR
      (g.target_instance=s.instance AND g.target_generation=s.generation))
      WHERE s.slot=1 AND g.subject='S1' AND (g.binding='slot_only' OR
      (s.instance=1 AND s.generation=7))
      AND g.lease_until>? AND g.{revoked}=0 ORDER BY g.grant_id DESC LIMIT 1""", (t,)).fetchone()


def apply_event(writer, scenario, t):
    sid, _, identity, grant_event, delta, cooperation, binding = scenario
    refs = writer.execute("SELECT refs FROM slots WHERE slot=1").fetchone()
    if identity in IDENTITY_WRITES and cooperation == "cooperative" and refs and refs[0]:
        return False
    writer.execute("BEGIN IMMEDIATE")
    if identity == "move": writer.execute("UPDATE slots SET location=1 WHERE slot=1")
    elif identity == "recreate":
        writer.execute("DELETE FROM slots WHERE slot=1")
        writer.execute("INSERT INTO slots VALUES(1,'A',2,8,0,0)")
    elif identity == "rebind": writer.execute("UPDATE slots SET payload='B',instance=2,generation=8 WHERE slot=1")
    elif identity == "delete": writer.execute("DELETE FROM slots WHERE slot=1")
    elif identity == "reuse": writer.execute("UPDATE slots SET payload='B',instance=2,generation=7 WHERE slot=1")
    if binding == "slot_only": writer.execute("UPDATE grants SET binding='slot_only'")
    if grant_event == "expired": writer.execute("UPDATE grants SET lease_until=0")
    elif grant_event == "revoked":
        writer.execute("UPDATE grants SET revoked=1")
        if delta == 0: writer.execute("UPDATE grants SET revoked_visible=1")
        else: writer.execute("INSERT INTO revoke_queue VALUES('G1',?)", (t + delta,))
    elif grant_event == "reissued":
        writer.execute("UPDATE grants SET revoked=1,revoked_visible=1")
        writer.execute("INSERT INTO grants VALUES('G2','S1',1,7,1,20,0,0,'object_ref')")
    writer.commit()
    return True


def drain(writer, step):
    writer.execute("BEGIN IMMEDIATE")
    writer.execute("""UPDATE grants SET revoked_visible=1 WHERE grant_id IN
      (SELECT grant_id FROM revoke_queue WHERE due_step<=?)""", (step,))
    writer.execute("DELETE FROM revoke_queue WHERE due_step<=?", (step,))
    writer.commit()


def observe(witness):
    slot = witness.execute("SELECT payload,instance,generation,location FROM slots WHERE slot=1").fetchone()
    grants = witness.execute("SELECT grant_id,target_instance,target_generation,target_slot,lease_until,revoked,revoked_visible,binding FROM grants ORDER BY grant_id").fetchall()
    return slot, grants


def trial(reader, writer, witness, method, scenario, cut):
    reset(writer); t = 0; deferred = False; selects = 0
    def event():
        nonlocal t
        t += 1
        return apply_event(writer, scenario, t)
    if cut == "before_v": check(event(), "unexpected pre-validation delay")
    if method == "snapshot": reader.execute("BEGIN")
    passed = guard(reader, t=t) is not None; selects += 1
    if method == "pin" and passed:
        passed = reader.execute("UPDATE slots SET refs=refs+1 WHERE slot=1 AND instance=1 AND generation=7").rowcount == 1
    if cut == "after_v": deferred = not event()
    allowed = passed
    if passed and method == "recheck": allowed = guard(reader, t=t) is not None; selects += 1
    if cut == "after_r": deferred = not event()
    slot, grants = observe(witness); t_u = t
    authoritative = (slot is not None and tuple(slot[:3]) == ("A", 1, 7) and
        witness.execute("""SELECT 1 FROM grants WHERE subject='S1'
          AND target_instance=1 AND target_generation=7 AND target_slot=1
          AND lease_until>? AND revoked=0 LIMIT 1""", (t_u,)).fetchone() is not None)
    delivered = None
    if method == "use_atomic_barrier":
        drain(writer, t_u); allowed = True
    if method in ("use_atomic", "use_atomic_barrier"):
        row = guard(reader, t=t_u); selects += 1
        delivered = row[0] if row else None
    elif allowed:
        row = reader.execute("SELECT payload FROM slots WHERE slot=1").fetchone()
        delivered = row[0] if row else None
    if method == "snapshot": reader.commit()
    if method == "pin" and passed:
        # The protected identity is the release guard.  X03 deliberately
        # violates it; clean up its still-owned ref after recording the breach.
        released = reader.execute("UPDATE slots SET refs=refs-1 WHERE slot=1 AND instance=1 AND generation=7").rowcount
        if not released and scenario[0] == "X03":
            released = reader.execute("UPDATE slots SET refs=refs-1 WHERE slot=1 AND refs>0").rowcount
        check(released == 1, "lost pin")
    if deferred or cut == "after_u": check(event(), "undrained write")
    # Advance logical propagation only after U; it cannot retroactively change delivery.
    lag = 0
    while writer.execute("SELECT 1 FROM revoke_queue LIMIT 1").fetchone():
        t += 1; lag += 1; drain(writer, t)
    check(writer.execute("SELECT 1 FROM revoke_queue LIMIT 1").fetchone() is None,
          "revocation queue did not converge")
    check(writer.execute("SELECT 1 FROM grants WHERE revoked=1 AND revoked_visible=0 LIMIT 1").fetchone() is None,
          "revocation did not become visible")
    refs = witness.execute("SELECT COALESCE(sum(refs),0) FROM slots").fetchone()[0]
    mismatch = slot is None or tuple(slot[:3]) != ("A", 1, 7)
    wrong = delivered is not None and (not authoritative or delivered != "A")
    return {"case_id": f"{scenario[0]}:{method}:{cut}", "path": method,
      "scenario": scenario[0], "category": scenario[1], "identity_event": scenario[2],
      "grant_event": scenario[3], "cut": cut, "delta": scenario[4],
      "writer_cooperation": scenario[5], "t_u": t_u,
      "observed_identity": slot, "observed_grant": grants,
      "authoritative_valid": authoritative, "payload_match": delivered == "A",
      "read_attempted": bool(allowed), "delivered": delivered, "wrong": wrong,
      "rejected_valid": authoritative and delivered is None, "missing": slot is None,
      "revoked_delivery": delivered is not None and not authoritative and
          not mismatch and scenario[3] == "revoked",
      "expired_delivery": delivered is not None and not authoritative and
          not mismatch and scenario[3] == "expired",
      "identity_mismatch_delivery": delivered is not None and mismatch,
      "deferred_writes": int(deferred), "revocation_lag_steps": lag if
          scenario[3] == "revoked" and not authoritative else 0,
      "guard_selects": selects, "refs_leak": refs}


def run():
    with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
        conns = setup(stack, Path(tmp) / "lease.sqlite")
        for method in METHODS:
            for scenario in SCENARIOS:
                for cut in CUTS:
                    yield trial(*conns, method, scenario, cut)


if __name__ == "__main__":
    rows = list(run()); check(len(rows) == 360, "incomplete sweep")
    for row in rows: print(json.dumps(row, sort_keys=True, separators=(",", ":")))
