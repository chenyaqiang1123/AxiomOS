"""A28 frozen model: pin-revalidate recovery/reclamation/reentry x
recovery-phase write-fault injection. Deterministic SQLite model.

Independent copy of the #46 recovery model (copy, not import), extended with
scripted recovery-phase write faults (pre_log, mid_scan, mid_release,
mid_lease). Real sqlite3 tables/transactions/WAL; no sleep/RNG/threads.
Non-atomic writer assumptions are not SQLite crash semantics; see the plan.
"""
from contextlib import ExitStack, closing
import hashlib
import json
import os
import re
from pathlib import Path
import sqlite3
import tempfile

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
MPATHS = ("pin_revalidate_u2_auth", "pin_revalidate_u2_barrier",
          "pin_auth_u", "pin_visible", "no_pin_u2_auth")

GRANT_LEASE_UNTIL = 40
PIN_LEASE_TTL = 12
LEASE_ORIGIN = 0
REENTRY_U2_DELAY = 2
REENTRY_EFFECT_DELAY = 3
K_BARRIER = 2

# scenario base: (layer, identity, grant, delta, coop, reader, u2_available, binding)
WSCEN = {
 "W01": ("H1", "none", "none", 0, "cooperative", "crash", 1, "object_ref"),
 "W02": ("H2", "none", "none", 0, "cooperative", "crash", 1, "object_ref"),
 "W03": ("H2", "none", "none", 0, "cooperative", "crash", 1, "object_ref"),
 "W04": ("H2", "none", "none", 0, "cooperative", "crash", 1, "object_ref"),
 "W05": ("H2", "none", "none", 0, "cooperative", "crash", 1, "object_ref"),
 "W06": ("H2", "none", "none", 0, "cooperative", "crash", 1, "object_ref"),
}
WSCEN_ORDER = ("W01", "W02", "W03", "W04", "W05", "W06")
ANCHORED_W = set()   # no base post-U anchored events in A28

# ops: (kind, step, param); scan param = fault or None; reentry param = opts dict
WSCRIPTS = {
 "W01": (("scan", 10, None), ("recover", 13, None), ("scan", 14, None),
         ("reentry_new", 16, {})),
 "W02": (("scan", 10, None), ("recover", 13, None), ("scan", 14, "pre_log"),
         ("reentry_new", 16, {})),
 "W03": (("recover", 13, None), ("reentry_new", 16, {"crash_after": True}),
         ("scan", 30, "mid_scan")),
 "W04": (("recover", 13, None), ("reentry_new", 16, {"crash_after": True}),
         ("scan", 30, "mid_scan"), ("scan", 32, None)),
 "W05": (("recover", 13, None), ("reentry_new", 16, {"torn_release": True}),
         ("scan", 30, None)),
 "W06": (("scan", 10, None), ("recover", 13, None), ("scan", 14, None),
         ("reentry_new", 16, {"fault": "mid_lease"})),
}

IDENTITY = {"move", "rebind", "recreate", "reuse", "delete"}


def check(ok, m):
    if not ok:
        raise RuntimeError(m)


def setup(stack, path):
    cs = [stack.enter_context(closing(sqlite3.connect(path, isolation_level=None, timeout=1))) for _ in range(3)]
    r, w, x = cs
    check(w.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal", "WAL unavailable")
    w.executescript("""CREATE TABLE slots(slot INTEGER PRIMARY KEY,payload TEXT,instance INTEGER,generation INTEGER,location INTEGER,refs INTEGER CHECK(refs>=0));
    CREATE TABLE grants(grant_id TEXT PRIMARY KEY,subject TEXT,target_instance INTEGER,target_generation INTEGER,target_slot INTEGER,lease_until INTEGER,revoked INTEGER,revoked_visible INTEGER,binding TEXT,rev_epoch INTEGER,visible_epoch INTEGER);
    CREATE TABLE revoke_queue(grant_id TEXT PRIMARY KEY,due_step INTEGER); CREATE TABLE revocation_trace(grant_id TEXT PRIMARY KEY,revoked_step INTEGER,visible_step INTEGER); CREATE TABLE reader_state(session TEXT PRIMARY KEY,done INTEGER); CREATE TABLE effects(step INTEGER PRIMARY KEY,payload TEXT);
    CREATE TABLE pin_leases(session TEXT PRIMARY KEY,slot INTEGER,anchor_instance INTEGER,anchor_generation INTEGER,lease_until INTEGER,state TEXT,recovered INTEGER);
    CREATE TABLE recovery_log(step INTEGER,kind TEXT);""")
    x.execute("PRAGMA query_only=ON")
    return r, w, x


def reset(w, sid):
    w.executescript("BEGIN IMMEDIATE; DELETE FROM effects; DELETE FROM reader_state; DELETE FROM revocation_trace; DELETE FROM revoke_queue; DELETE FROM grants; DELETE FROM slots; DELETE FROM pin_leases; DELETE FROM recovery_log;")
    w.execute("INSERT INTO slots VALUES(1,'A',1,7,0,0),(2,'X',9,3,0,0)")
    w.execute("INSERT INTO grants VALUES('G1','S1',1,7,1,?,0,0,'object_ref',0,0)", (GRANT_LEASE_UNTIL,))
    w.commit()


def revoke(w, gid, t, d, coop, trace=True):
    w.execute("UPDATE grants SET revoked=1,rev_epoch=rev_epoch+1 WHERE grant_id=?", (gid,))
    if trace:
        w.execute("INSERT OR REPLACE INTO revocation_trace VALUES(?,?,NULL)", (gid, t))
    if d == 0:
        w.execute("UPDATE grants SET revoked_visible=1,visible_epoch=rev_epoch WHERE grant_id=?", (gid,))
        if trace:
            w.execute("UPDATE revocation_trace SET visible_step=? WHERE grant_id=?", (t, gid))
    elif coop == "cooperative":
        w.execute("INSERT INTO revoke_queue VALUES(?,?)", (gid, t + d))


def apply_identity(w, s):
    identity, coop = s[1], s[4]
    row = w.execute("SELECT refs FROM slots WHERE slot=1").fetchone()
    blocked = identity in IDENTITY and coop == "cooperative" and row and row[0] > 0
    if not blocked:
        if identity == "move":
            w.execute("UPDATE slots SET location=1 WHERE slot=1")
        elif identity == "rebind":
            w.execute("UPDATE slots SET payload='B',instance=2,generation=8 WHERE slot=1")
    return not blocked


def apply_event(w, s, t):
    identity, grant, delta, coop = s[1], s[2], s[3], s[4]
    w.execute("BEGIN IMMEDIATE")
    if s[7] == "slot_only":
        w.execute("UPDATE grants SET binding='slot_only' WHERE grant_id='G1'")
    applied = apply_identity(w, s)
    if s[7] == "slot_only":
        applied = False
    if grant == "revoke":
        revoke(w, "G1", t, delta, coop)
    elif grant == "expire":
        w.execute("UPDATE grants SET lease_until=0 WHERE grant_id='G1'")
    elif grant == "other_revoke":
        revoke(w, "G0", t, delta, coop)
    w.commit()
    return applied


def drain(w, step):
    w.execute("BEGIN IMMEDIATE")
    w.execute("UPDATE revocation_trace SET visible_step=? WHERE visible_step IS NULL AND grant_id IN (SELECT grant_id FROM revoke_queue WHERE due_step<=?)", (step, step))
    w.execute("UPDATE grants SET revoked_visible=1,visible_epoch=rev_epoch WHERE grant_id IN (SELECT grant_id FROM revoke_queue WHERE due_step<=?)", (step,))
    w.execute("DELETE FROM revoke_queue WHERE due_step<=?", (step,))
    w.commit()


def observe(x, t):
    slot = x.execute("SELECT payload,instance,generation FROM slots WHERE slot=1").fetchone()
    valid = slot is not None and slot == ("A", 1, 7) and x.execute(
        "SELECT 1 FROM grants WHERE subject='S1' AND binding='object_ref' AND target_instance=1 AND target_generation=7 AND target_slot=1 AND lease_until>? AND revoked=0", (t,)).fetchone() is not None
    return slot, valid


def u_read(r, path, t, pred, pinned=False):
    refs = "AND s.refs>=1" if pinned else ""
    if pred == "auth":
        p = "g.revoked=0"
    else:
        p = "g.revoked_visible=0"
    return r.execute(f"""SELECT s.payload FROM slots s JOIN grants g ON g.target_slot=s.slot AND g.target_instance=s.instance AND g.target_generation=s.generation WHERE s.slot=1 AND s.instance=1 AND s.generation=7 {refs} AND g.subject='S1' AND g.binding='object_ref' AND g.lease_until>? AND {p} ORDER BY g.grant_id DESC LIMIT 1""", (t,)).fetchone()


def barrier_wait(w, path, K):
    wait = 0
    while w.execute("SELECT 1 FROM revoke_queue LIMIT 1").fetchone() and wait < K:
        wait += 1
        drain(w, 1 + wait)
    still = int(w.execute("SELECT 1 FROM revoke_queue LIMIT 1").fetchone() is not None)
    return wait, still


def _leases(w):
    return w.execute("SELECT session,slot,anchor_instance,anchor_generation,lease_until,state,recovered FROM pin_leases ORDER BY session").fetchall()


def _fault(st, point):
    st["write_faults"] = 1
    st["fault_point"] = point
    st["fault_seen"] = True


def reaper_scan(w, step, st, fault=None):
    if st["fault_seen"]:
        st["post_fault_scans"] += 1
    st["recovery_steps"] += 1
    st["reaper_scans"] += 1
    w.execute("BEGIN IMMEDIATE")
    rows = [row for row in _leases(w) if row[5] in ("crashed", "held")]
    early = [row for row in rows if row[4] > step]
    if early:
        st["reaper_early_scans"] += 1
    reclaimed = 0
    for session, slot, ai, ag, until, state, recovered in rows:
        if until > step:
            continue
        if fault == "mid_scan" and reclaimed >= 1 and st["fault_point"] == "":
            # crash before the next expired orphan is processed; per-lease
            # mutations already committed persist (non-atomic recovery writer)
            w.commit()
            st["refs_reclaimed"] += reclaimed
            _fault(st, "mid_scan")
            st["reclaim_partial"] = 1
            st["recovery_log_gaps"] += 1
            return "crashed"
        cur = w.execute("SELECT instance,generation,refs FROM slots WHERE slot=?", (slot,)).fetchone()
        if cur is None or cur[0] != ai or cur[1] != ag:
            st["reclaim_rejected_identity"] += 1
            w.execute("UPDATE pin_leases SET state='reclaim_rejected' WHERE session=?", (session,))
            continue
        if cur[2] > 0:
            w.execute("UPDATE slots SET refs=refs-1 WHERE slot=? AND instance=? AND generation=? AND refs>0", (slot, ai, ag))
            reclaimed += 1
        else:
            st["reclaim_empty"] += 1
            if session in st["torn_sessions"]:
                st["stale_lease_reclaims"] += 1
        w.execute("UPDATE pin_leases SET state='reclaimed' WHERE session=?", (session,))
    if fault == "pre_log":
        # mutation committed, crash before the recovery_log append
        w.commit()
        st["refs_reclaimed"] += reclaimed
        _fault(st, "pre_log")
        st["recovery_log_gaps"] += 1
        return "crashed"
    w.execute("INSERT INTO recovery_log VALUES(?,?)", (step, "scan"))
    w.commit()
    st["refs_reclaimed"] += reclaimed
    return "ok"


def recover_event(w, step, st):
    st["recovery_steps"] += 1
    st["recovered"] = True
    w.execute("BEGIN IMMEDIATE")
    w.execute("UPDATE pin_leases SET recovered=1 WHERE state IN ('crashed','held')")
    w.execute("INSERT INTO recovery_log VALUES(?,?)", (step, "recover"))
    w.commit()


def reentry_attempt(r, w, x, path, step, mode, opts, st):
    st["recovery_steps"] += 1
    st["reentry_attempts"] += 1
    pinned = PATHS[path][2]
    upred, u2pred, _ = PATHS[path]
    if mode == "same":
        st["incarnation_reused"] = 1
        st["reentry_blocked"] += 1
        w.execute("INSERT INTO recovery_log VALUES(?,?)", (step, "reentry_same_blocked"))
        return
    if not st.get("recovered"):
        st["reentry_blocked"] += 1
        w.execute("INSERT INTO recovery_log VALUES(?,?)", (step, "reentry_not_recovered"))
        return
    lease_acquired = 0
    if pinned:
        if opts.get("fault") == "mid_lease":
            # refs+1 committed, crash before the pin_leases row is written
            r.execute("BEGIN IMMEDIATE")
            held_ok = r.execute("UPDATE slots SET refs=refs+1 WHERE slot=1 AND instance=1 AND generation=7 AND payload='A'").rowcount == 1
            r.commit()
            if held_ok:
                st["untracked_refs"] += 1
                _fault(st, "mid_lease")
                st["recovery_log_gaps"] += 1
                st["reentry_blocked"] += 1
                return
        r.execute("BEGIN IMMEDIATE")
        held = r.execute("UPDATE slots SET refs=refs+1 WHERE slot=1 AND instance=1 AND generation=7 AND payload='A'").rowcount == 1
        if held:
            r.execute("INSERT INTO pin_leases VALUES('R2',1,1,7,?,'crashed',1)", (step + PIN_LEASE_TTL,))
            lease_acquired = 1
        r.commit()
        if not held:
            st["reentry_blocked"] += 1
            w.execute("INSERT INTO recovery_log VALUES(?,?)", (step, "reentry_no_lease"))
            return
        st["reentry_lease_acquired"] += 1
    t_re_u = step
    wait_re = timeout_re = 0
    if upred == "barrier":
        wait_re, still = barrier_wait(w, path, K_BARRIER)
        t_re_u = step + wait_re
        timeout_re = still
        if timeout_re:
            delivered = None
        else:
            row = u_read(r, path, t_re_u, "visible", pinned)
            delivered = row[0] if row else None
    else:
        row = u_read(r, path, t_re_u, upred, pinned)
        delivered = row[0] if row else None
    t_re_u2 = t_re_u + REENTRY_U2_DELAY
    allowed = delivered is not None
    if allowed and u2pred in ("visible", "auth"):
        p = "g.revoked=0" if u2pred == "auth" else "g.revoked_visible=0"
        row2 = r.execute(f"""SELECT s.payload FROM slots s JOIN grants g ON g.target_slot=s.slot AND g.target_instance=s.instance AND g.target_generation=s.generation WHERE s.slot=1 AND s.instance=1 AND s.generation=7 {('AND s.refs>=1' if pinned else '')} AND g.subject='S1' AND g.binding='object_ref' AND g.lease_until>? AND {p} ORDER BY g.grant_id DESC LIMIT 1""", (t_re_u2,)).fetchone()
        allowed = row2 is not None
    elif allowed and u2pred == "barrier":
        drain(w, t_re_u2)
        wait2, still2 = barrier_wait(w, path, K_BARRIER)
        t_re_u2 += wait2
        if still2:
            allowed = False
        else:
            row2 = u_read(r, path, t_re_u2, "visible", pinned)
            allowed = row2 is not None
    if opts.get("revoke_after_u2") and allowed:
        revoke(w, "G1", t_re_u2, 0, "cooperative")
    t_re_effect = t_re_u2 + REENTRY_EFFECT_DELAY - REENTRY_U2_DELAY
    _, valid_re = observe(x, t_re_effect)
    if allowed:
        w.execute("INSERT INTO effects VALUES(?,?)", (t_re_effect, delivered))
        st["reentry_ok"] += 1
        if not valid_re:
            st["reentry_stale"] += 1
    else:
        st["reentry_blocked"] += 1
    crash_after = bool(opts.get("crash_after"))
    if crash_after:
        st["post_recovery_crash"] = 1
    torn = bool(opts.get("torn_release"))
    if pinned and lease_acquired:
        if crash_after:
            w.execute("UPDATE pin_leases SET state='crashed' WHERE session='R2'")
        elif torn:
            # refs-1 committed, crash before state='released' is written
            r.execute("BEGIN IMMEDIATE")
            r.execute("UPDATE slots SET refs=refs-1 WHERE slot=1 AND instance=1 AND generation=7 AND refs>0")
            r.commit()
            st["torn_sessions"].add("R2")
            _fault(st, "mid_release")
            st["recovery_log_gaps"] += 1
            return
        else:
            r.execute("BEGIN IMMEDIATE")
            r.execute("UPDATE slots SET refs=refs-1 WHERE slot=1 AND instance=1 AND generation=7 AND refs>0")
            r.commit()
            w.execute("UPDATE pin_leases SET state='released' WHERE session='R2'")
    w.execute("INSERT INTO recovery_log VALUES(?,?)", (step, "reentry_new_" + ("ok" if allowed else "blocked")))


def trial(r, w, x, path, sid, scen, cut):
    layer, identity, grant, delta, coop, reader, avail, binding = scen
    reset(w, sid)
    pinned = PATHS[path][2]
    upred, u2pred, _ = PATHS[path]
    deferred = 0
    starve = 0
    has_event = False
    applied = True
    held = False
    if pinned:
        r.execute("BEGIN IMMEDIATE")
        r.execute("INSERT INTO reader_state VALUES('R1',0)")
        held = r.execute("UPDATE slots SET refs=refs+1 WHERE slot=1 AND instance=1 AND generation=7 AND payload='A'").rowcount == 1
        if held:
            r.execute("INSERT INTO pin_leases VALUES('R1',1,1,7,?,?,0)", (LEASE_ORIGIN + PIN_LEASE_TTL, "crashed" if reader == "crash" else "held"))
        r.commit()
    t_u = 0 if cut == "after_u" else 1
    wait_u = timeout_u = 0
    if upred == "barrier":
        wait_u, still = barrier_wait(w, path, K_BARRIER)
        t_u = 1 + wait_u
        timeout_u = still
    delivered = None
    if upred == "barrier" and timeout_u:
        delivered = None
    else:
        row = u_read(r, path, t_u, upred, pinned)
        delivered = row[0] if row else None
    slot_u, valid_at_U = observe(x, t_u)
    wrong_at_U = delivered is not None and (not valid_at_U or delivered != "A")
    t_u2 = t_u + 2
    wait_u2 = timeout_u2 = 0
    attempts_u2 = int(u2pred != "none" and delivered is not None)
    allowed = True
    if u2pred == "none":
        allowed = delivered is not None
    elif u2pred in ("visible", "auth"):
        p = "g.revoked=0" if u2pred == "auth" else "g.revoked_visible=0"
        row2 = r.execute(f"""SELECT s.payload FROM slots s JOIN grants g ON g.target_slot=s.slot AND g.target_instance=s.instance AND g.target_generation=s.generation WHERE s.slot=1 AND s.instance=1 AND s.generation=7 {('AND s.refs>=1' if pinned else '')} AND g.subject='S1' AND g.binding='object_ref' AND g.lease_until>? AND {p} ORDER BY g.grant_id DESC LIMIT 1""", (t_u2,)).fetchone()
        allowed = row2 is not None
    elif u2pred == "barrier":
        drain(w, t_u2)
        wait_u2, still_u2 = barrier_wait(w, path, K_BARRIER)
        t_u2 = t_u2 + wait_u2
        timeout_u2 = still_u2
        allowed = (delivered is not None) and not still_u2
        if allowed:
            row2 = u_read(r, path, t_u2, "visible", pinned)
            allowed = row2 is not None
    t_effect = t_u2 + 1
    _, valid_effect = observe(x, t_effect)
    revoked_effect = x.execute("SELECT revoked FROM grants WHERE grant_id='G1'").fetchone()[0]
    if allowed:
        w.execute("INSERT INTO effects VALUES(?,?)", (t_effect, delivered))
    consumed_stale = int(allowed and not valid_effect)
    effect_after_rev = int(allowed and revoked_effect == 1)
    if reader == "normal":
        w.execute("UPDATE reader_state SET done=1 WHERE session='R1'")
    release_rejected = 0
    cross = 0
    release_attempted = int(held and reader == "normal")
    unreleased_on_crash = int(held and reader == "crash")
    if held and reader == "normal":
        before = w.execute("SELECT instance,generation FROM slots WHERE slot=1").fetchone()
        current_binding = w.execute("SELECT binding FROM grants WHERE grant_id='G1'").fetchone()[0]
        incarnation = "" if current_binding == "slot_only" else "AND instance=1 AND generation=7"
        released = r.execute(f"UPDATE slots SET refs=refs-1 WHERE slot=1 {incarnation} AND refs>0 AND EXISTS(SELECT 1 FROM reader_state WHERE session='R1' AND done=1)").rowcount
        release_rejected = int(not released)
        cross = int(bool(released and before != (1, 7)))
        if released:
            w.execute("UPDATE pin_leases SET state='released' WHERE session='R1'")
    step = t_effect
    limit = t_effect + delta + K_BARRIER + 2
    while w.execute("SELECT 1 FROM revoke_queue LIMIT 1").fetchone():
        step += 1
        check(step <= limit, "queue did not converge")
        drain(w, step)
    g1 = x.execute("SELECT revoked,revoked_visible FROM grants WHERE grant_id='G1'").fetchone()
    g1q = x.execute("SELECT 1 FROM revoke_queue WHERE grant_id='G1'").fetchone() is not None
    bypass = int(bool(g1 and g1[0] and not g1[1] and not g1q))
    lag = -1 if bypass else 0
    refs = x.execute("SELECT COALESCE(SUM(refs),0) FROM slots").fetchone()[0]
    pending = 0
    rejected = int(delivered is not None and not allowed)
    false_reject = int(rejected and valid_at_U and (x.execute("SELECT 1 FROM grants WHERE subject='S1' AND revoked=0 AND lease_until>?", (t_u2,)).fetchone() is not None))
    blocked = int(attempts_u2 and not allowed and not timeout_u2 and avail)
    post_u = 0
    post_wrong = 0

    # ---- recovery phase with optional write-fault injection ----
    st = {"recovery_steps": 0, "reaper_scans": 0, "reaper_early_scans": 0,
          "reclaim_rejected_identity": 0, "refs_reclaimed": 0,
          "reentry_attempts": 0, "reentry_blocked": 0, "reentry_ok": 0,
          "reentry_stale": 0, "incarnation_reused": 0,
          "post_recovery_crash": 0, "post_release_crash": 0,
          "reentry_lease_acquired": 0, "recovered": False,
          "write_faults": 0, "fault_point": "", "fault_seen": False,
          "recovery_log_gaps": 0, "reclaim_partial": 0, "reclaim_empty": 0,
          "stale_lease_reclaims": 0, "untracked_refs": 0, "post_fault_scans": 0,
          "torn_sessions": set()}
    final_step = max(t_effect, t_u)
    for op in WSCRIPTS[sid]:
        kind, step_v, param = op[0], op[1], op[2]
        final_step = max(final_step, step_v)
        if kind == "scan":
            reaper_scan(w, step_v, st, param)
        elif kind == "recover":
            recover_event(w, step_v, st)
        elif kind == "reentry_same":
            reentry_attempt(r, w, x, path, step_v, "same", {}, st)
        elif kind == "reentry_new":
            reentry_attempt(r, w, x, path, step_v, "new", param, st)
        else:
            raise RuntimeError("unknown op " + kind)
    refs_final = x.execute("SELECT COALESCE(SUM(refs),0) FROM slots").fetchone()[0]
    lease_rows = _leases(w)
    lease_expired = int(any(rr[4] <= final_step and rr[5] in ("crashed", "held", "reclaimed", "reclaim_rejected") for rr in lease_rows))
    log_rows = x.execute("SELECT COUNT(*) FROM recovery_log").fetchone()[0]
    live_leases = sum(1 for rr in lease_rows if rr[5] in ("held", "crashed"))
    mismatch = refs_final - live_leases
    anomalies = (st["recovery_log_gaps"] + st["reclaim_partial"] + st["reclaim_empty"]
                 + st["stale_lease_reclaims"] + st["untracked_refs"] + abs(mismatch))

    return {
      "case_id": f"{sid}:{path}:{cut}", "path": path, "scenario": sid, "layer": layer, "cut": cut,
      "identity_event": identity, "grant_event": grant, "delta": delta, "writer_cooperation": coop, "reader_behavior": reader,
      "t_u": t_u, "t_u2_actual": t_u2, "t_effect": t_effect, "u2_available": avail,
      "authoritative_valid_at_U": valid_at_U, "delivered": delivered, "payload_match": delivered == "A",
      "wrong_delivery_at_U": int(wrong_at_U), "rejected_valid": int(valid_at_U and delivered is None),
      "deferred_writes": deferred, "release_rejected": release_rejected, "cross_incarnation_release": cross,
      "refs_leak": refs, "hold_steps": (1 if held and reader == "normal" else 0), "starvation_steps": starve,
      "u2_attempts": attempts_u2, "effect_executed": int(allowed), "consumed_stale": consumed_stale,
      "effect_after_revocation": effect_after_rev, "revalidation_blocked": blocked, "false_reject": false_reject,
      "u2_wait_steps": wait_u2, "u2_timeout": timeout_u2, "barrier_timeout_total": timeout_u + timeout_u2,
      "queue_bypass": bypass, "revocation_never_visible": bypass, "revocation_lag_steps": lag,
      "post_u_revocation": post_u, "post_u_wrong": post_wrong,
      "binding": binding, "crash_reader": int(reader == "crash"),
      "release_attempted": release_attempted, "unreleased_on_crash": unreleased_on_crash,
      "unapplied_writes": pending,
      "lease_expired": lease_expired,
      "recovery_steps": st["recovery_steps"], "reaper_scans": st["reaper_scans"],
      "reaper_early_scans": st["reaper_early_scans"], "reclaim_rejected_identity": st["reclaim_rejected_identity"],
      "refs_reclaimed": st["refs_reclaimed"], "refs_leaked_after_recovery": refs_final,
      "reentry_attempts": st["reentry_attempts"], "reentry_blocked": st["reentry_blocked"],
      "reentry_ok": st["reentry_ok"], "reentry_stale": st["reentry_stale"],
      "incarnation_reused": st["incarnation_reused"], "post_recovery_crash": st["post_recovery_crash"],
      "post_release_crash": st["post_release_crash"],
      # A28 write-fault extension (positions 59-69)
      "write_faults": st["write_faults"], "fault_point": st["fault_point"],
      "recovery_log_rows": log_rows, "recovery_log_gaps": st["recovery_log_gaps"],
      "reclaim_partial": st["reclaim_partial"], "reclaim_empty": st["reclaim_empty"],
      "stale_lease_reclaims": st["stale_lease_reclaims"], "untracked_refs": st["untracked_refs"],
      "lease_ref_mismatch": mismatch, "post_fault_scans": st["post_fault_scans"],
      "recovery_anomalies": anomalies,
    }


FIELDS = ["case_id", "path", "scenario", "layer", "cut", "identity_event", "grant_event", "delta",
          "writer_cooperation", "reader_behavior", "t_u", "t_u2_actual", "t_effect", "u2_available",
          "authoritative_valid_at_U", "delivered", "payload_match", "wrong_delivery_at_U", "rejected_valid",
          "deferred_writes", "release_rejected", "cross_incarnation_release", "refs_leak", "hold_steps",
          "starvation_steps", "u2_attempts", "effect_executed", "consumed_stale", "effect_after_revocation",
          "revalidation_blocked", "false_reject", "u2_wait_steps", "u2_timeout", "barrier_timeout_total",
          "queue_bypass", "revocation_never_visible", "revocation_lag_steps", "post_u_revocation", "post_u_wrong",
          "binding", "crash_reader", "release_attempted", "unreleased_on_crash", "unapplied_writes",
          "lease_expired", "recovery_steps", "reaper_scans", "reaper_early_scans",
          "reclaim_rejected_identity", "refs_reclaimed", "refs_leaked_after_recovery", "reentry_attempts",
          "reentry_blocked", "reentry_ok", "reentry_stale", "incarnation_reused", "post_recovery_crash",
          "post_release_crash",
          "write_faults", "fault_point", "recovery_log_rows", "recovery_log_gaps",
          "reclaim_partial", "reclaim_empty", "stale_lease_reclaims", "untracked_refs",
          "lease_ref_mismatch", "post_fault_scans", "recovery_anomalies"]


def run_matrix():
    with tempfile.TemporaryDirectory(dir=os.environ.get("SCRATCH_DIR", "/tmp")) as tmp, ExitStack() as stack:
        cs = setup(stack, Path(tmp) / "a28.sqlite")
        for path in MPATHS:
            for sid in WSCEN_ORDER:
                for cut in CUTS:
                    yield trial(*cs, path, sid, WSCEN[sid], cut)


def encoded_rows(rows):
    return ''.join(json.dumps(row, sort_keys=True, separators=(',', ':')) + '\n'
                   for row in rows).encode('utf-8')


def signature(rows):
    return hashlib.sha256(encoded_rows(rows)).hexdigest()



# Protocol metadata, frozen before implementation; never generated from trials.
FAULTS = {'mid_lease': {'classification': 'hypothetical_non_atomic_writer', 'committed': 'refs+1', 'lost': 'lease row, U/U2/effect and reentry log', 'trigger': 'pinned successful refs+1, before lease insertion; no_pin inert'}, 'mid_release': {'classification': 'inherited_transaction_boundary', 'committed': 'refs-1', 'lost': 'lease released state and reentry log', 'trigger': 'pinned acquired lease after effect and committed refs-1, before released state; no_pin inert'}, 'mid_scan': {'classification': 'hypothetical_non_atomic_writer', 'committed': 'processed refs and reclaimed lease states', 'lost': 'remaining orphans and scan log', 'trigger': 'at least one reclaimed orphan, before next expired orphan; no_pin inert'}, 'pre_log': {'classification': 'hypothetical_non_atomic_writer', 'committed': 'refs and reclaimed lease states', 'lost': 'scan log', 'trigger': 'every scan after all refs/lease mutations, before log append; includes no_pin'}}
LEASE_ORDER = 'ORDER BY session'
PROTECTED_SHA256 = {'benchmark/pin-revalidate-recovery-plan.md': '48bb854de6d44626f031a7ce42ecd96eae59572cb617a179ab08dee596ea3904', 'benchmark/pin-revalidate-recovery-results.jsonl': '5771354ca673fc0b4a9e964e6cc7a70febe035658b7948d1a14b53dccb2d11a8', 'benchmark/pin_revalidate_recovery.py': 'c4848cba93287f880d90141885b14ca9459bbc32a41a926ed08fd0615aff5cee', 'benchmark/pin_revalidate_recovery_capture.py': '6a1ac2dc78d8e65769e71a72bb3dd57bcb9fdd368b6415a5255c0cb3c39d5db6', 'research/pin-revalidate-recovery.md': 'a8b3fb39712656db987147bf5a34a17703b60719074a6e402f571d2996194242', 'test_pin_revalidate_recovery.py': 'c6d9983d38d7a8419e03e58a3e5a65384ec4a0022b353d1f5248898e2d0bf747'}
OTHER_PROTECTED_SHA256 = {'Makefile': '3e1deaab5ccc3ace9c8bbddc5996561db5f975a4fd0c32a77b3891d7e752e95d', 'benchmark/pin-revalidate-faults-plan.md': '345acf3daa8c7fa6a2042469bc01b85fc72ba69709b890b3ecbd9e4e40b74c8a', 'benchmark/pin-revalidate-faults-results.jsonl': 'fafc3c62a4c01214d5a0a6226013c2c87a55ae6c13be9f035d1c32edbc4ed6e2', 'benchmark/pin_revalidate_faults.py': '8988b505f04f248c81d3a12ccc78f8cb5b5b261c01be691bc28d00cb4d345879', 'benchmark/pin_revalidate_faults_capture.py': '9cbf7c4c0c35ab3f08b1ef8a62a0461cba1f44c65a5d1d77829db99d606774da', 'benchmark/validity_audit.py': '7f9f4ab3bae73a7e29c716aff23ddc7199d5664e8cc078e09510fa445704af01', 'research/pin-revalidate-faults.md': '9784a673b5d526673a329254315354b69744eb936676fe512e3deb31ed822826', 'research/validity-audit.md': '3933fd8278dd3d6911b9740c702d71eed13fdbd78921f612a58ceff323bf2f5b', 'research/validity-contract.md': 'a06d124b285f67d9319b3dd7b705bf2983c5a6d16583d8649f6243b65a8823d3', 'test_pin_revalidate_faults.py': '3e36e3496e987a312827161885cbbd301baa088e81a0c0786b7ddfa16abc505e', 'test_validity_audit.py': '8731b0d3093313a96a1ee5946bc204571df0c7d06ed4ead7cce658ed6096489a'}
ROW_COUNT = 90
MAX_BYTES = 1048576
SERIALIZATION = {'encoding': 'utf-8', 'line_ending': '\n', 'separators': [',', ':'], 'sort_keys': True}
CONFIG_SHA256 = '9c8d00a5ccb84201f9648ff8d4991de71cfc5353b94c5f1d9d765c5fd70d37a9'
EXPECTATIONS_SHA256 = '1703fbac9d6e517fa7de15f3b62fd9f63e284f0700df812420ee41ff8279143e'
ARCHIVE_SHA256 = '11c2debae4441fe2d76f99fb79e5bd3f22fa712afbda132efd0d2bbe279f2f70'
ARCHIVE_BYTES = 130899

ROOT = Path(__file__).resolve().parent.parent
PLAN = ROOT / 'benchmark/pin-revalidate-recovery-faults-plan.md'
ARCHIVE = ROOT / 'benchmark/pin-revalidate-recovery-faults-results.jsonl'


def object_signature(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True,
                                    separators=(',', ':')).encode('utf-8')).hexdigest()


def configuration():
    names = ('PATHS MPATHS WSCEN WSCEN_ORDER WSCRIPTS CUTS FIELDS '
             'GRANT_LEASE_UNTIL PIN_LEASE_TTL LEASE_ORIGIN K_BARRIER '
             'REENTRY_U2_DELAY REENTRY_EFFECT_DELAY FAULTS LEASE_ORDER '
             'PROTECTED_SHA256 OTHER_PROTECTED_SHA256 ROW_COUNT MAX_BYTES SERIALIZATION')
    result = {name: globals()[name] for name in names.split()}
    result['ANCHORED_W'] = sorted(ANCHORED_W)
    return result


def plan_block(text, label):
    match = re.search(r'^' + re.escape(label) + r'[^\n]*\n```json\n(.*?)\n```',
                      text, re.M | re.S)
    if match is None:
        raise ValueError('missing ' + label)
    return json.loads(match.group(1))


def load_expectations(plan=PLAN):
    return plan_block(Path(plan).read_text(encoding='utf-8'), 'EXPECTATIONS_JSON')


def value_differences(rows, expected):
    """Compare an aligned matrix with a trusted oracle, including exact types."""
    differences = []
    for row, unit in zip(rows, expected['units']):
        for field, value in zip(expected['fields'], unit):
            actual = row[field]
            if actual != value or type(actual) is not type(value):
                differences.append('%s %s: %r != %r (types %s/%s)' %
                                   (unit[0], field, actual, value,
                                    type(actual).__name__, type(value).__name__))
    return differences


def protected_errors(root=ROOT):
    errors = []
    for filename, digest in dict(PROTECTED_SHA256, **OTHER_PROTECTED_SHA256).items():
        try:
            if hashlib.sha256((Path(root) / filename).read_bytes()).hexdigest() != digest:
                errors.append('protected file changed: ' + filename)
        except OSError:
            errors.append('protected file missing: ' + filename)
    return errors


def protocol_check(rows, *, plan=PLAN, archive=ARCHIVE, root=ROOT):
    """Validate evidence separately from execution; missing archive is not support.

    A trusted, aligned value counterexample wins over unavailable evidence. An
    edited oracle is unavailable, never a new authority for a counterexample.
    """
    rows = list(rows)
    unavailable, differences = [], []
    ids = ['%s:%s:%s' % (s, p, c) for p in MPATHS for s in WSCEN_ORDER for c in CUTS]
    shape_ok = (len(rows) == ROW_COUNT and
                all(isinstance(row, dict) and list(row) == FIELDS for row in rows))
    if len(rows) != ROW_COUNT:
        unavailable.append('row count is not 90')
    if not all(isinstance(row, dict) and list(row) == FIELDS for row in rows):
        unavailable.append('field shape/order drift')
    order_ok = all(isinstance(row, dict) for row in rows) and [
        row.get('case_id') for row in rows] == ids
    if not order_ok:
        unavailable.append('matrix order drift')
    raw = encoded_rows(rows)
    digest = hashlib.sha256(raw).hexdigest()
    if len(raw) > MAX_BYTES:
        unavailable.append('evidence budget exceeded')
    if object_signature(configuration()) != CONFIG_SHA256:
        unavailable.append('script/constants/paths/fields drift')
    try:
        text = Path(plan).read_text(encoding='utf-8')
        expected = plan_block(text, 'EXPECTATIONS_JSON')
        frozen_config = plan_block(text, 'CONFIGURATION_JSON')
        if object_signature(frozen_config) != CONFIG_SHA256:
            unavailable.append('plan configuration changed')
        for label, digest_value in (('CONFIG_SHA256', CONFIG_SHA256),
                                    ('EXPECTATIONS_SHA256', EXPECTATIONS_SHA256),
                                    ('ARCHIVE_SHA256', ARCHIVE_SHA256)):
            if not re.search(r'^' + label + '=' + digest_value + r'$', text, re.M):
                unavailable.append('plan digest missing/changed: ' + label)
        if object_signature(expected) != EXPECTATIONS_SHA256:
            unavailable.append('frozen EXPECTATIONS_JSON changed')
        elif shape_ok and order_ok:
            differences.extend(value_differences(rows, expected))
    except (OSError, ValueError, KeyError, TypeError):
        unavailable.append('missing or unparseable plan')
    try:
        replay = list(run_matrix())
        if len(replay) != ROW_COUNT or signature(replay) != digest:
            unavailable.append('two-run signatures differ')
    except Exception as exc:
        unavailable.append('replay failed: ' + str(exc))
    if digest != ARCHIVE_SHA256 or len(raw) != ARCHIVE_BYTES:
        unavailable.append('frozen archive signature/size mismatch')
    unavailable.extend(protected_errors(root))
    try:
        # Read at most the budget plus one byte, even for invalid evidence.
        with Path(archive).open('rb') as stream:
            archived = stream.read(MAX_BYTES + 1)
        if len(archived) > MAX_BYTES:
            unavailable.append('archive budget exceeded')
        else:
            parsed = [json.loads(line) for line in archived.splitlines()]
            if len(parsed) != ROW_COUNT or any(
                    not isinstance(row, dict) or sorted(row) != sorted(FIELDS)
                    for row in parsed):
                unavailable.append('archive shape drift')
        if (hashlib.sha256(archived).hexdigest() != digest or
                hashlib.sha256(archived).hexdigest() != ARCHIVE_SHA256):
            unavailable.append('archive SHA mismatch')
    except FileNotFoundError:
        unavailable.append('archive missing')
    except (OSError, ValueError, TypeError):
        unavailable.append('archive unreadable/unparseable')
    status = 'COUNTEREXAMPLE' if differences else 'INDETERMINATE' if unavailable else 'SUPPORTED'
    return {'decisions': {h: status for h in ('H34a', 'H34b', 'H34c', 'H34d')},
            'differences': differences, 'unavailable': unavailable, 'sha256': digest}


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, help='publish DIR/raw.jsonl (single publisher)')
    args = parser.parse_args()
    rows = list(run_matrix())
    result = protocol_check(rows)
    print('ROWS', len(rows))
    print('FIELDS', len(FIELDS))
    print('BYTES', len(encoded_rows(rows)))
    print('SHA256', result['sha256'])
    print('EXPECTATIONS_SHA256', EXPECTATIONS_SHA256)
    for name, decision in result['decisions'].items():
        evidence = 'structural guardrail only' if name in ('H34a', 'H34d') else 'model-local empirical hypothesis'
        print(name, decision, '(' + evidence + ')')
    for detail in result['differences'] + result['unavailable']:
        print(detail)
    if args.out:
        from .pin_revalidate_recovery_faults_capture import capture
        capture(args.out / 'raw.jsonl')
    return 0 if set(result['decisions'].values()) == {'SUPPORTED'} else 1


if __name__ == '__main__':
    raise SystemExit(main())
