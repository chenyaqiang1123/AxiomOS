"""Deterministic SQLite model: pin-revalidate recovery / lease reclamation / reentry.

Derived from benchmark/pin_revalidate_faults.py (copy, not import) and extended
with deterministic recovery-phase script steps (lease expiry, reaper scans,
recovery/restart, reentry). Real sqlite3 tables/transactions; no sleep/RNG.
Independent #38 copy; see pin-revalidate-recovery-plan.md for the frozen protocol.
"""
from contextlib import ExitStack, closing
import json
import os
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

# Frozen recovery constants
GRANT_LEASE_UNTIL = 40     # grant lease horizon (base used 10; >> all t used here)
PIN_LEASE_TTL = 12         # pin lease valid while lease_until > step; expiry at step >= 12
LEASE_ORIGIN = 0           # reserve step for the base-phase holder
REENTRY_U2_DELAY = 2
REENTRY_EFFECT_DELAY = 3   # u2 + 1
K_BARRIER = 2

# scenario base: (layer, identity, grant, delta, coop, reader, u2_available, binding)
RSCEN = {
 "R01": ("H1", "none", "none", 0, "cooperative", "normal", 1, "object_ref"),
 "R02": ("H1", "none", "none", 0, "cooperative", "crash",  1, "object_ref"),
 "R03": ("H1", "none", "none", 0, "cooperative", "crash",  1, "object_ref"),
 "R04": ("H2", "none", "none", 0, "cooperative", "crash",  1, "object_ref"),
 "R05": ("H1", "none", "none", 0, "cooperative", "crash",  1, "object_ref"),
 "R06": ("H2", "rebind", "none", 0, "uncooperative", "crash", 1, "object_ref"),
 "R07": ("H2", "none", "none", 0, "cooperative", "crash",  1, "object_ref"),
 "R08": ("H2", "none", "revoke", 1, "uncooperative", "crash", 1, "object_ref"),
}
RSCEN_ORDER = ("R01", "R02", "R03", "R04", "R05", "R06", "R07", "R08")
ANCHORED_R = {"R06", "R08"}   # post-U anchored events (X03/X06 style), cut-independent

SCRIPTS = {
 "R01": (("scan", 14), ("crash_after_release", 15)),
 "R02": (("scan", 10), ("recover", 13), ("scan", 14)),
 "R03": (("recover", 13),),
 "R04": (("scan", 10), ("recover", 13), ("reentry_same", 14), ("scan", 16)),
 "R05": (("scan", 14), ("recover", 15), ("reentry_new", 16, {})),
 "R06": (("recover", 13), ("scan", 14), ("reentry_new", 16, {})),
 "R07": (("scan", 14), ("recover", 15),
         ("reentry_new", 16, {"revoke_after_u2": True, "crash_after": True}),
         ("scan", 26), ("scan", 30)),
 "R08": (("scan", 14), ("recover", 15), ("reentry_new", 16, {})),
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


def reaper_scan(w, step, st):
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
        cur = w.execute("SELECT instance,generation,refs FROM slots WHERE slot=?", (slot,)).fetchone()
        if cur is None or cur[0] != ai or cur[1] != ag:
            st["reclaim_rejected_identity"] += 1
            w.execute("UPDATE pin_leases SET state='reclaim_rejected' WHERE session=?", (session,))
            continue
        if cur[2] > 0:
            w.execute("UPDATE slots SET refs=refs-1 WHERE slot=? AND instance=? AND generation=? AND refs>0", (slot, ai, ag))
            reclaimed += 1
        w.execute("UPDATE pin_leases SET state='reclaimed' WHERE session=?", (session,))
    w.execute("INSERT INTO recovery_log VALUES(?,?)", (step, "scan"))
    w.commit()
    st["refs_reclaimed"] += reclaimed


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
        # frozen: a crashed holder incarnation cannot be resumed; old refs/identity reuse refused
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
    # fresh U read for the reentered session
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
    # fresh U2 revalidation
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
    if pinned and lease_acquired:
        if crash_after:
            w.execute("UPDATE pin_leases SET state='crashed' WHERE session='R2'")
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
    has_event = (identity in IDENTITY or grant in ("revoke", "expire", "other_revoke"))
    # R scenarios are not cut_placed; R06/R08 anchored post-U (like X03/X06)
    cut_placed = False
    applied = not has_event
    if cut == "before_v" and cut_placed and has_event:
        applied = apply_event(w, scen, 1)
    held = False
    if pinned:
        r.execute("BEGIN IMMEDIATE")
        r.execute("INSERT INTO reader_state VALUES('R1',0)")
        held = r.execute("UPDATE slots SET refs=refs+1 WHERE slot=1 AND instance=1 AND generation=7 AND payload='A'").rowcount == 1
        if held:
            r.execute("INSERT INTO pin_leases VALUES('R1',1,1,7,?,?,0)", (LEASE_ORIGIN + PIN_LEASE_TTL, "crashed" if reader == "crash" else "held"))
        r.commit()
    if cut == "after_v" and cut_placed and has_event:
        applied = apply_event(w, scen, 1)
        deferred = int(not applied and identity in IDENTITY and coop == "cooperative" and held)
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
    if cut == "after_u" and cut_placed and has_event:
        applied = apply_event(w, scen, 1)
    if sid in ANCHORED_R:
        apply_event(w, scen, 1)
    t_u2 = t_u + 2
    wait_u2 = timeout_u2 = 0
    attempts_u2 = int(u2pred != "none" and delivered is not None)
    allowed = True
    if u2pred == "none":
        allowed = delivered is not None
    elif u2pred in ("visible", "auth"):
        if not avail:
            allowed = False
        else:
            p = "g.revoked=0" if u2pred == "auth" else "g.revoked_visible=0"
            row2 = r.execute(f"""SELECT s.payload FROM slots s JOIN grants g ON g.target_slot=s.slot AND g.target_instance=s.instance AND g.target_generation=s.generation WHERE s.slot=1 AND s.instance=1 AND s.generation=7 {('AND s.refs>=1' if pinned else '')} AND g.subject='S1' AND g.binding='object_ref' AND g.lease_until>? AND {p} ORDER BY g.grant_id DESC LIMIT 1""", (t_u2,)).fetchone()
            allowed = row2 is not None
    elif u2pred == "barrier":
        drain(w, t_u2)
        wait_u2, still_u2 = barrier_wait(w, path, K_BARRIER)
        t_u2 = t_u2 + wait_u2
        timeout_u2 = still_u2
        if not avail:
            allowed = False
        elif still_u2:
            allowed = False
        else:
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
    if deferred:
        for _ in range(K_BARRIER if reader != "normal" else 1):
            if apply_identity(w, scen):
                break
            starve += 1
    # convergence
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
    pending = int(held and reader == "crash" and identity in IDENTITY and coop == "cooperative" and not applied)
    rejected = int(delivered is not None and not allowed)
    false_reject = int(rejected and valid_at_U and (x.execute("SELECT 1 FROM grants WHERE subject='S1' AND revoked=0 AND lease_until>?", (t_u2,)).fetchone() is not None))
    blocked = int(attempts_u2 and not allowed and not timeout_u2 and avail)
    post_u = int(grant == "revoke" and cut == "after_u")
    post_wrong = int(post_u and delivered is not None and not valid_effect and allowed)

    # ---- recovery phase ----
    st = {"recovery_steps": 0, "reaper_scans": 0, "reaper_early_scans": 0,
          "reclaim_rejected_identity": 0, "refs_reclaimed": 0,
          "reentry_attempts": 0, "reentry_blocked": 0, "reentry_ok": 0,
          "reentry_stale": 0, "incarnation_reused": 0,
          "post_recovery_crash": 0, "post_release_crash": 0,
          "reentry_lease_acquired": 0, "recovered": False}
    final_step = max(t_effect, t_u)
    for op in SCRIPTS[sid]:
        kind, step_v = op[0], op[1]
        final_step = max(final_step, step_v)
        if kind == "scan":
            reaper_scan(w, step_v, st)
        elif kind == "recover":
            recover_event(w, step_v, st)
        elif kind == "reentry_same":
            reentry_attempt(r, w, x, path, step_v, "same", {}, st)
        elif kind == "reentry_new":
            reentry_attempt(r, w, x, path, step_v, "new", op[2], st)
        elif kind == "crash_after_release":
            st["recovery_steps"] += 1
            st["post_release_crash"] = 1
            w.execute("INSERT INTO recovery_log VALUES(?,?)", (step_v, "crash_after_release"))
        else:
            raise RuntimeError("unknown op " + kind)
    refs_final = x.execute("SELECT COALESCE(SUM(refs),0) FROM slots").fetchone()[0]
    lease_rows = _leases(w)
    lease_expired = int(any(rr[4] <= final_step and rr[5] in ("crashed", "held", "reclaimed", "reclaim_rejected") for rr in lease_rows))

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
      # recovery extension (positions 45-58)
      "lease_expired": lease_expired,
      "recovery_steps": st["recovery_steps"], "reaper_scans": st["reaper_scans"],
      "reaper_early_scans": st["reaper_early_scans"], "reclaim_rejected_identity": st["reclaim_rejected_identity"],
      "refs_reclaimed": st["refs_reclaimed"], "refs_leaked_after_recovery": refs_final,
      "reentry_attempts": st["reentry_attempts"], "reentry_blocked": st["reentry_blocked"],
      "reentry_ok": st["reentry_ok"], "reentry_stale": st["reentry_stale"],
      "incarnation_reused": st["incarnation_reused"], "post_recovery_crash": st["post_recovery_crash"],
      "post_release_crash": st["post_release_crash"],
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
          "post_release_crash"]


def run_matrix():
    with tempfile.TemporaryDirectory(dir=os.environ.get("SCRATCH_DIR", "/tmp")) as tmp, ExitStack() as stack:
        cs = setup(stack, Path(tmp) / "pr.sqlite")
        for path in MPATHS:
            for sid in RSCEN_ORDER:
                for cut in CUTS:
                    yield trial(*cs, path, sid, RSCEN[sid], cut)


# Protocol validation is separate from model execution: no oracle drives a trial.
import hashlib
import re

ROOT = Path(__file__).resolve().parent.parent
PLAN = ROOT / 'benchmark/pin-revalidate-recovery-plan.md'
ARCHIVE = ROOT / 'benchmark/pin-revalidate-recovery-results.jsonl'


def encoded_rows(rows):
    return ''.join(json.dumps(row, sort_keys=True, separators=(',', ':')) + '\n'
                   for row in rows).encode('utf-8')


def signature(rows):
    return hashlib.sha256(encoded_rows(rows)).hexdigest()


def load_expectations(plan=PLAN):
    for block in re.findall(r'```json\s*\n(.*?)\n```', Path(plan).read_text(), re.S):
        obj = json.loads(block)
        if isinstance(obj, dict) and obj.get('schema') == 'axiom.pin-revalidate-recovery.expectations.v1':
            return obj
    raise ValueError('missing EXPECTATIONS_JSON')


def configuration():
    return [PATHS, MPATHS, RSCEN, RSCEN_ORDER, CUTS, SCRIPTS, sorted(ANCHORED_R),
            K_BARRIER, GRANT_LEASE_UNTIL, PIN_LEASE_TTL, LEASE_ORIGIN,
            REENTRY_U2_DELAY, REENTRY_EFFECT_DELAY, FIELDS]


def object_signature(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def protocol_check(rows, *, plan=PLAN, archive=ARCHIVE):
    """Return all four three-state decisions plus diagnostics; replay independently.

    Before capture, missing archive is INDETERMINATE but all other checks still run.
    Capture may publish only after these checks succeed except for that absence.
    """
    unavailable, differences = [], []
    if len(rows) != 120:
        unavailable.append('row count is not 120')
    if any(list(row) != FIELDS for row in rows):
        unavailable.append('field order is not the frozen 58 fields')
    ids = [f'{s}:{p}:{c}' for p in MPATHS for s in RSCEN_ORDER for c in CUTS]
    if [row.get('case_id') for row in rows] != ids:
        unavailable.append('matrix order drift')
    if object_signature(configuration()) != CONFIG_SHA256:
        unavailable.append('script/constants/paths/fields drift')
    try:
        expected = load_expectations(plan)
        if (len(expected['fields']) != 58 or len(set(expected['fields'])) != 58
                or len(expected['units']) != 120
                or any(len(unit) != 58 for unit in expected['units'])):
            unavailable.append('invalid expectation shape')
        elif (expected['fields'] != FIELDS or expected['paths'] != list(MPATHS)
              or expected['scenarios'] != list(RSCEN_ORDER) or expected['cuts'] != list(CUTS)):
            unavailable.append('expectation schema/order drift')
        else:
            if object_signature(expected) != EXPECTATIONS_SHA256:
                differences.append('frozen EXPECTATIONS_JSON changed')
            for row, unit in zip(rows, expected['units']):
                for field, value in zip(expected['fields'], unit):
                    if row.get(field) != value or type(row.get(field)) is not type(value):
                        differences.append(f"{unit[0]} {field}: {row.get(field)!r} != {value!r}")
                        break
    except (OSError, ValueError, KeyError, TypeError):
        unavailable.append('missing or unparseable expectations')
    try:
        replay = list(run_matrix())
        if signature(rows) != signature(replay):
            unavailable.append('two-run signatures differ')
    except Exception as exc:
        unavailable.append('replay failed: ' + str(exc))
    for filename, digest in PROTECTED_SHA256.items():
        try:
            if hashlib.sha256((ROOT / filename).read_bytes()).hexdigest() != digest:
                unavailable.append('#38 frozen file changed: ' + filename)
        except OSError:
            unavailable.append('#38 frozen file missing: ' + filename)
    try:
        raw = Path(archive).read_bytes()
        if hashlib.sha256(raw).hexdigest() != signature(rows):
            unavailable.append('archive SHA mismatch')
    except FileNotFoundError:
        unavailable.append('archive missing')
    status = 'COUNTEREXAMPLE' if differences else 'INDETERMINATE' if unavailable else 'SUPPORTED'
    return {'decisions': {h: status for h in ('H33a', 'H33b', 'H33c', 'H33d')},
            'differences': differences, 'unavailable': unavailable, 'sha256': signature(rows)}

CONFIG_SHA256 = '1c0d411007500e4d369a6c07145d36f3894199f5280a7cc381ac7fd8eea93931'
EXPECTATIONS_SHA256 = 'f1f25a11f0ffacc04df278b4d41287240a81e59193f0d979b5eb9163cb74fd81'
PROTECTED_SHA256 = {'benchmark/pin_revalidate_faults.py': '8988b505f04f248c81d3a12ccc78f8cb5b5b261c01be691bc28d00cb4d345879', 'benchmark/pin_revalidate_faults_capture.py': '9cbf7c4c0c35ab3f08b1ef8a62a0461cba1f44c65a5d1d77829db99d606774da', 'benchmark/pin-revalidate-faults-plan.md': '345acf3daa8c7fa6a2042469bc01b85fc72ba69709b890b3ecbd9e4e40b74c8a', 'benchmark/pin-revalidate-faults-results.jsonl': 'fafc3c62a4c01214d5a0a6226013c2c87a55ae6c13be9f035d1c32edbc4ed6e2', 'research/pin-revalidate-faults.md': '9784a673b5d526673a329254315354b69744eb936676fe512e3deb31ed822826', 'test_pin_revalidate_faults.py': '3e36e3496e987a312827161885cbbd301baa088e81a0c0786b7ddfa16abc505e'}

if __name__ == '__main__':
    rows = list(run_matrix())
    result = protocol_check(rows)
    print('ROWS', len(rows))
    print('SHA256', result['sha256'], 'BYTES', len(encoded_rows(rows)))
    for name, decision in result['decisions'].items():
        print(name, decision)
    for detail in result['differences'] + result['unavailable']:
        print(detail)
    raise SystemExit(0 if all(v == 'SUPPORTED' for v in result['decisions'].values()) else 1)
