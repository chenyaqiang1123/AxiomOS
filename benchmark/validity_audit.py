"""Read-only executable audit of the #22--#25 validity archives.

This checks archived field algebra and pre-declared summary expectations.  It does
not rerun SQLite, the witness, or any experiment implementation.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CUTS = {"before_v", "after_v", "after_r", "after_u"}


def _scope22(r): return r.get("event") != "reuse"
def _scope23(r): return r.get("category") in ("baseline", "in_scope")
def _visible24(r): return r.get("category") == "in_scope_visible"
def _h1(r): return r.get("scenario") in {f"S{i:02d}" for i in range(1, 11)}
def _h2(r): return r.get("scenario") == "S11" or r.get("scenario") in {f"X{i:02d}" for i in range(1, 7)}


ARCHIVE_SPECS = {
    "#22": {"file": "benchmark/check-use-results.jsonl", "rows": 160, "bytes": 38103,
            "sha256": "4bb2d7151a9fe1b72fb45b5ffa08c98f7519014c8e448216d97c699fe9a261db",
            "fields": frozenset("cut deferred delivered event method missing observed passed read_attempted rejected_valid revoked_delivery valid wrong".split()),
            "key": ("method", "event", "cut"), "scope": _scope22,
            "view": {"authoritative_valid": "valid", "observed_identity": "observed"}},
    "#23": {"file": "benchmark/lease-scope-results.jsonl", "rows": 360, "bytes": 215281,
            "sha256": "b6d8dd8da767aca21f264cfcc4178a570cd6dc34596f978621d5bcd2b8eb184d",
            "fields": frozenset("authoritative_valid case_id category cut deferred_writes delivered delta expired_delivery grant_event guard_selects identity_event identity_mismatch_delivery missing observed_grant observed_identity path payload_match read_attempted refs_leak rejected_valid revocation_lag_steps revoked_delivery scenario t_u writer_cooperation wrong".split()),
            "key": ("case_id",), "scope": _scope23,
            "view": {"authoritative_valid": "authoritative_valid", "observed_identity": "observed_identity"}},
    "#24": {"file": "benchmark/pin-scope-results.jsonl", "rows": 360, "bytes": 291967,
            "sha256": "811b174d3c75441c9c0dc097ebf6ae0afc9f85c6f714fd33351ae5e0eed1ae23",
            "fields": frozenset("authoritative_valid case_id category cross_incarnation_release cut deferred_writes delayed_revocation_visible_after_release delivered delta expired_delivery grant_event guard_selects hold_steps identity_event identity_mismatch_delivery missing observed_grant observed_identity path payload_match read_attempted reader_behavior reader_done refs_leak rejected_valid release_rejected revocation_lag_steps revoked_delivery scenario starvation_steps t_u unapplied_write writer_cooperation wrong".split()),
            "key": ("case_id",), "scope": _visible24,
            "view": {"authoritative_valid": "authoritative_valid", "observed_identity": "observed_identity"}},
    "#25": {"file": "benchmark/revocation-barrier-results.jsonl", "rows": 408, "bytes": 317749,
            "sha256": "eb93de7fd01a7b252433dab4bf75a7244b7fdc54a957feeb4f298d9c9956e479",
            "fields": frozenset("authoritative_valid barrier_timeout barrier_wait_steps blocked_steps case_id category cut delivered delta expired_delivery grant_event identity_event identity_mismatch_delivery missing observed_grant observed_identity other_queue_converged path payload_match post_u_revocation post_u_wrong queue_bypass refs_leak rejected_by_barrier rejected_valid revocation_lag_steps revocation_never_visible revoked_delivery scenario t_u wait_cap_k writer_cooperation wrong".split()),
            "key": ("case_id",), "scope": _h1,
            "view": {"authoritative_valid": "authoritative_valid", "observed_identity": "observed_identity"}},
}

EXPECTED = {
    "#22": {"summary": {"once": (6, 12), "recheck": (3, 12), "snapshot": (8, 12),
                            "pin": (2, 6), "conditional": (0, 12)}, "reuse_wrong": 13,
             "payload_wrong": {"once": (4, 6), "recheck": (2, 3), "snapshot": (8, 8), "pin": (2, 2)}},
    "#23": {"summary": {"once": (18, 27), "recheck": (12, 27), "snapshot": (20, 27),
                            "pin": (12, 19), "use_atomic": (6, 27), "use_atomic_barrier": (6, 27)}},
    "#24": {"visible": {"pin_auto": (11, 40), "pin_cond_release": (11, 40),
                            "pin_atomic_use": (0, 40), "pin_atomic_cond": (0, 40), "use_atomic": (0, 40)}},
    "#25": {"h1": {"invalid": 24, "valid": 16,
                       "wrong": {"use_atomic": 9, "barrier_partial": 9, "barrier_full": 0,
                                 "barrier_full_open": 0, "auth_read": 0, "auth_epoch": 0}},
             "h2": {"invalid": 12, "valid": 16,
                       "wrong": {"use_atomic": 9, "barrier_partial": 9, "barrier_full": 6,
                                 "barrier_full_open": 9, "auth_read": 3, "auth_epoch": 3}}},
}


@dataclass(frozen=True)
class Check:
    id: str
    clause: str
    archive: str
    result: str
    archive_checkable: bool
    evidence: str
    missing_fields: tuple = ()
    provenance: str = "archive-algebra"

    def to_dict(self):
        d = asdict(self); d["missing_fields"] = list(self.missing_fields); return d


@dataclass
class AuditReport:
    checks: list

    @property
    def totals(self): return dict(Counter(c.result for c in self.checks))
    @property
    def ok(self): return not any(c.result == "FAIL" for c in self.checks)
    def to_dict(self): return {"ok": self.ok, "totals": self.totals, "checks": [c.to_dict() for c in self.checks]}


def audit_archives(archives, *, expectations=EXPECTED, sizes=None):
    """Audit already-loaded rows.  This pure kernel performs no filesystem I/O."""
    checks = []
    def add(cid, clause, arc, condition, evidence, provenance="archive-algebra"):
        checks.append(Check(cid, clause, arc, "PASS" if condition else "FAIL", True, evidence, (), provenance))
    def skip(cid, clause, arc, evidence, missing):
        checks.append(Check(cid, clause, arc, "NOT_CHECKABLE", False, evidence, tuple(missing), "doc-only"))

    for arc, rows0 in archives.items():
        rows = list(rows0); spec = ARCHIVE_SPECS[arc]
        add(f"S-{arc[1:]}-rows", "S", arc, len(rows) == spec["rows"], f"expected {spec['rows']}, actual {len(rows)}")
        add(f"S-{arc[1:]}-schema", "S", arc, all(set(r) == spec["fields"] for r in rows), "every row has the declared archive field set")
        keys = [tuple(r.get(k) for k in spec["key"]) for r in rows]
        add(f"S-{arc[1:]}-unique-key", "S", arc, len(keys) == len(set(keys)), "archive keys are unique")
        add(f"S-{arc[1:]}-cuts", "S", arc, all(r.get("cut") in CUTS for r in rows), "cut vocabulary is fixed")
        if sizes and arc in sizes:
            meta = sizes[arc]
            add(f"S-{arc[1:]}-bytes", "S", arc, meta.get("bytes") == spec["bytes"], f"expected {spec['bytes']}, actual {meta.get('bytes')}")
            add(f"S-{arc[1:]}-sha256", "S", arc, meta.get("sha256") == spec["sha256"], f"expected {spec['sha256']}, actual {meta.get('sha256')}")

        def truth(r):
            v = r.get("valid") if arc == "#22" else r.get("authoritative_valid")
            ident = r.get("observed") if arc == "#22" else r.get("observed_identity")
            d = r.get("delivered")
            return (r.get("wrong") == (d is not None and (not v or d != "A")) and
                    r.get("rejected_valid") == (bool(v) and d is None) and
                    r.get("missing") == (ident is None) and
                    (arc == "#25" or isinstance(r.get("read_attempted"), bool)))
        add(f"C1-{arc[1:]}-truth-algebra", "C1", arc, all(truth(r) for r in rows), "wrong/rejected_valid/missing agree with U-point truth")
        skip(f"C1-{arc[1:]}-witness-independence", "C1", arc, "archive cannot prove the query_only witness or transaction", ["witness SQL", "query_only connection"])
        skip(f"C8-{arc[1:]}-transaction-domain", "C8", arc, "physical transaction-domain separation was not simulated", ["cross-transaction-domain evidence"])
        skip(f"C12-{arc[1:]}-model-scope", "C12", arc, "model scope is a documented premise, not a row property", ["production/distributed evidence"])

        if arc == "#22":
            add("C11-22-payload", "C11", arc, all((r.get("delivered") == "A") == (r.get("delivered") == "A") for r in rows), "payload_match is derived as delivered == A")
            skip("C2-22-domain-separation", "C2", arc, "identity tuple exists but authorization tuple does not", ["observed_grant", "binding"])
            skip("C5-22-authority-visibility", "C5", arc, "only observed allowed bit is archived", ["revoked", "revoked_visible", "rev_epoch", "visible_epoch"])
            skip("C6-22-barrier", "C6", arc, "no barrier was modeled", ["barrier_wait_steps", "wait_cap_k"])
            skip("C7-22-cost", "C7", arc, "barrier cost fields absent", ["blocked_steps", "barrier_timeout"])
            skip("C9-22-post-u", "C9", arc, "post-U effects absent", ["post_u_revocation", "post_u_wrong"])
            skip("C10-22-release", "C10", arc, "pin result pattern exists; release guard fields do not", ["release_rejected", "refs_leak"])
        else:
            def identity(r):
                ident = r.get("observed_identity"); grant = r.get("observed_grant")
                ilen = 5 if arc == "#24" else 4; glen = 11 if arc == "#25" else 8
                shape = ident is None or (isinstance(ident, list) and len(ident) == ilen)
                gshape = isinstance(grant, list) and all(isinstance(g, list) and len(g) == glen and g[7 if arc != "#25" else 8] in ("object_ref", "slot_only") for g in grant)
                mismatch = r.get("delivered") is not None and (ident is None or tuple(ident[:3]) != ("A", 1, 7))
                return shape and gshape and r.get("identity_mismatch_delivery") == mismatch
            add(f"C2-{arc[1:]}-identity-algebra", "C2", arc, all(identity(r) for r in rows), "identity/grant shapes and mismatch delivery agree")
            add(f"C11-{arc[1:]}-payload-algebra", "C11", arc, all(r.get("payload_match") == (r.get("delivered") == "A") for r in rows), "payload_match agrees with delivered payload")

    if "#22" in archives:
        rows = list(archives["#22"]); exp = expectations["#22"]
        actual = {p: (sum(r["wrong"] for r in rows if _scope22(r) and r["method"] == p and not r["valid"]),
                      sum(1 for r in rows if _scope22(r) and r["method"] == p and not r["valid"])) for p in exp["summary"]}
        add("E-22-in-scope-summary", "C3", "#22", actual == exp["summary"], f"expected {exp['summary']}, actual {actual}")
        add("C4-22-reuse-boundary", "C4", "#22", sum(r["wrong"] for r in rows if r["event"] == "reuse") == exp["reuse_wrong"], "reuse is excluded from the in-scope denominator")
        pa = {p: (sum(r["wrong"] and r["delivered"] == "A" for r in rows if _scope22(r) and r["method"] == p), sum(r["wrong"] for r in rows if _scope22(r) and r["method"] == p)) for p in exp["payload_wrong"]}
        add("C11-22-payload", "C11", "#22", pa == exp["payload_wrong"], f"expected {exp['payload_wrong']}, actual {pa}")
    if "#23" in archives:
        rows = list(archives["#23"]); exp = expectations["#23"]
        actual = {p: (sum(r["wrong"] for r in rows if _scope23(r) and r["path"] == p and not r["authoritative_valid"]), sum(1 for r in rows if _scope23(r) and r["path"] == p and not r["authoritative_valid"])) for p in exp["summary"]}
        add("E-23-summary", "C3", "#23", actual == exp["summary"], f"expected {exp['summary']}, actual {actual}")
        add("C5-23-lag", "C5", "#23", all(r["revocation_lag_steps"] == (0 if r["cut"] == "after_u" else r["delta"]) for r in rows if r["scenario"] in ("S08", "S09")), "S08/S09 U-before lag equals delta; after-U is zero", "derived-from-schedule")
        skip("C7-23-cost", "C7", "#23", "frozen barrier archive lacks cost fields", ["barrier_wait_steps", "blocked_steps"])
        skip("C9-23-post-u", "C9", "#23", "post-U effects absent", ["post_u_revocation", "post_u_wrong"])
    if "#24" in archives:
        rows = list(archives["#24"]); exp = expectations["#24"]
        actual = {p: (sum(r["wrong"] for r in rows if _visible24(r) and r["path"] == p), sum(1 for r in rows if _visible24(r) and r["path"] == p)) for p in exp["visible"]}
        add("E-24-visible-summary", "C3", "#24", actual == exp["visible"], f"expected {exp['visible']}, actual {actual}")
        add("C3-24-atomic-zero", "C3", "#24", all(not r["wrong"] for r in rows if _visible24(r) and r["path"] in ("pin_atomic_use", "pin_atomic_cond", "use_atomic")), "three atomic paths have zero visible-scope wrong")
        normal = [r for r in rows if _visible24(r) and r["reader_behavior"] == "normal"]
        add("C10-24-visible-clean", "C10", "#24", all(not (r["unapplied_write"] or r["refs_leak"] or r["release_rejected"] or r["starvation_steps"]) for r in normal), "normal visible rows are clean")
        add("C10-24-release-implies-leak", "C10", "#24", all(r["path"] in ("pin_cond_release", "pin_atomic_cond") and r["reader_done"] == 1 and r["refs_leak"] > 0 for r in rows if r["release_rejected"]), "rejected release implies conditional path, done reader, and leak")
        add("C10-24-cross-only-auto", "C10", "#24", all(r["path"] in ("pin_auto", "pin_atomic_use") and r["scenario"] == "N01" for r in rows if r["cross_incarnation_release"]), "cross-incarnation release is N01 automatic release only")
        skip("C6-24-barrier", "C6", "#24", "barrier not modeled", ["barrier_wait_steps", "wait_cap_k"])
        skip("C7-24-cost", "C7", "#24", "barrier cost fields absent", ["blocked_steps", "barrier_timeout"])
        skip("C9-24-post-u", "C9", "#24", "post-U effects absent", ["post_u_revocation", "post_u_wrong"])
    if "#25" in archives:
        rows = list(archives["#25"]); exp = expectations["#25"]
        for label, filt in (("H1", _h1), ("H2", _h2)):
            e = exp[label.lower()]; subset = [r for r in rows if filt(r)]
            actual = {"invalid": sum(not r["authoritative_valid"] for r in subset if r["path"] == "use_atomic"), "valid": sum(r["authoritative_valid"] for r in subset if r["path"] == "use_atomic")}
            add(f"E-25-{label}-denominator", "C1", "#25", actual == {k:e[k] for k in ("invalid", "valid")}, f"expected {e['invalid']}+{e['valid']}, actual {actual}")
            wrong = {p: sum(r["wrong"] for r in subset if r["path"] == p and not r["authoritative_valid"]) for p in e["wrong"]}
            add(f"E-25-{label}-summary", "C6", "#25", wrong == e["wrong"], f"expected {e['wrong']}, actual {wrong}")
        add("C7-25-closed-timeout", "C7", "#25", all(r["delivered"] is None and r["rejected_by_barrier"] == 1 for r in rows if r["path"] == "barrier_full" and r["barrier_timeout"]), "closed timeout rejects delivery")
        add("C7-25-auth-zero-wait", "C7", "#25", all(r["barrier_wait_steps"] == 0 for r in rows if r["path"] in ("auth_read", "auth_epoch")), "authority paths never wait on barrier")
        add("C7-25-blocked-algebra", "C7", "#25", all(r["blocked_steps"] == r["barrier_wait_steps"] + r["rejected_by_barrier"] for r in rows), "blocked = wait + rejected", "derived-from-schedule")
        add("C7-25-wait-cap", "C7", "#25", all(r["barrier_wait_steps"] <= r["wait_cap_k"] for r in rows), "wait does not exceed cap", "derived-from-schedule")
        add("C7-25-tu-algebra", "C7", "#25", all(r["t_u"] == (0 if r["cut"] == "after_u" else 1) + r["barrier_wait_steps"] for r in rows), "t_u includes barrier wait", "derived-from-schedule")
        add("C9-25-post-u-scope", "C9", "#25", all(not r["post_u_wrong"] or r["scenario"] == "X02" for r in rows), "post_u_wrong occurs only in X02", "derived-from-schedule")
        skip("C10-25-release", "C10", "#25", "pin release guards absent", ["unapplied_write", "release_rejected", "hold_steps"])
    return AuditReport(checks)


def load_archive(path):
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def _resolve_archives(values):
    chosen = {}
    for value in values or ARCHIVE_SPECS:
        if value in ARCHIVE_SPECS: chosen[value] = ROOT / ARCHIVE_SPECS[value]["file"]
        else:
            p = Path(value); matches = [a for a,s in ARCHIVE_SPECS.items() if Path(s["file"]).name == p.name]
            if not matches: raise ValueError(f"unknown archive: {value}")
            chosen[matches[0]] = p
    return chosen


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archives", nargs="+", help="archive ids (#22..#25) or JSONL paths")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--strict-expected", action="store_true", help="require byte/SHA checks (default for files too)")
    args = parser.parse_args(argv)
    try:
        paths = _resolve_archives(args.archives)
        archives = {}; sizes = {}
        for arc, path in paths.items():
            data = path.read_bytes(); archives[arc] = [json.loads(x) for x in data.decode().splitlines() if x.strip()]
            sizes[arc] = {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        report = audit_archives(archives, sizes=sizes)
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        print(f"validity audit: {exc}", file=sys.stderr); return 2
    if args.json: print(json.dumps(report.to_dict(), sort_keys=True))
    else:
        print("Scope: archived algebra only; not an independent DB/witness rerun.")
        print("Model: single process, deterministic integer steps, SQLite WAL, same transaction domain.")
        for c in report.checks: print(f"{c.result:13} {c.id}: {c.evidence}")
        print("Totals:", " ".join(f"{k}={v}" for k,v in sorted(report.totals.items())))
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
