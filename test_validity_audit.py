import copy
import hashlib
import json
import subprocess
import sys
import unittest
from pathlib import Path

from benchmark.validity_audit import ARCHIVE_SPECS, EXPECTED, audit_archives, load_archive

ROOT = Path(__file__).resolve().parent


class ValidityAuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.paths = {a: ROOT / s["file"] for a, s in ARCHIVE_SPECS.items()}
        cls.archives = {a: load_archive(p) for a, p in cls.paths.items()}
        cls.sha = {a: hashlib.sha256(p.read_bytes()).hexdigest() for a, p in cls.paths.items()}

    def fail_ids(self, archives=None, expectations=EXPECTED):
        report = audit_archives(archives or self.archives, expectations=expectations)
        return {c.id for c in report.checks if c.result == "FAIL"}

    def mutate(self, arc, predicate, **changes):
        archives = copy.deepcopy(self.archives)
        row = next(r for r in archives[arc] if predicate(r))
        row.update(changes)
        return archives

    def assertCaught(self, expected, archives=None, expectations=EXPECTED):
        report = audit_archives(archives or self.archives, expectations=expectations)
        self.assertFalse(report.ok)
        self.assertIn(expected, {c.id for c in report.checks if c.result == "FAIL"})

    def test_baseline(self):
        report = audit_archives(self.archives)
        self.assertTrue(report.ok)
        self.assertEqual([], [c for c in report.checks if c.result == "FAIL"])
        self.assertEqual(len(report.checks), len({c.id for c in report.checks}))

    def test_check_shape_and_not_checkable(self):
        report = audit_archives(self.archives)
        for c in report.checks:
            d = c.to_dict()
            self.assertTrue({"id", "clause", "archive", "result", "archive_checkable",
                             "evidence", "missing_fields", "provenance"} <= set(d))
        expected = {c.id for c in report.checks if c.result == "NOT_CHECKABLE"}
        self.assertEqual(expected, {c.id for c in report.checks if not c.archive_checkable})
        self.assertTrue({f"C8-{n}-transaction-domain" for n in (22, 23, 24, 25)} <= expected)
        self.assertTrue({f"C12-{n}-model-scope" for n in (22, 23, 24, 25)} <= expected)

    def test_cli_json_and_subset(self):
        cmd = [sys.executable, "-m", "benchmark.validity_audit", "--json"]
        proc = subprocess.run(cmd, cwd=ROOT, text=True, capture_output=True)
        data = json.loads(proc.stdout)
        self.assertEqual(proc.returncode, 0 if data["ok"] else 1)
        sub = subprocess.run(cmd + ["--archives", "#24"], cwd=ROOT, text=True, capture_output=True)
        payload = json.loads(sub.stdout)
        self.assertEqual(0, sub.returncode)
        self.assertEqual({"#24"}, {c["archive"] for c in payload["checks"]})

    def test_read_only_and_injection_sha_unchanged(self):
        before = {a: (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest()) for a,p in self.paths.items()}
        archives = self.mutate("#23", lambda r: True, wrong=True)
        audit_archives(archives)
        after = {a: (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest()) for a,p in self.paths.items()}
        self.assertEqual(before, after)

    def test_c8_is_document_only(self):
        checks = [c for c in audit_archives(self.archives).checks if c.clause == "C8"]
        self.assertEqual(4, len(checks))
        self.assertTrue(all(c.result == "NOT_CHECKABLE" and c.provenance == "doc-only" for c in checks))

    def test_m01(self):
        a = self.mutate("#23", lambda r: True); a["#23"][0]["wrong"] ^= True
        self.assertCaught("C1-23-truth-algebra", a)
    def test_m02(self):
        a = self.mutate("#22", lambda r: True); a["#22"][0]["valid"] ^= True
        self.assertCaught("C1-22-truth-algebra", a)
    def test_m03(self):
        a = self.mutate("#25", lambda r: True); a["#25"][0]["payload_match"] ^= True
        self.assertCaught("C11-25-payload-algebra", a)
    def test_m04(self):
        a = self.mutate("#22", lambda r: r["method"] == "snapshot" and r["wrong"] and r["delivered"] == "A", delivered="B")
        self.assertCaught("C11-22-payload-summary", a)
    def test_m05(self):
        a = self.mutate("#24", lambda r: r["category"] == "in_scope_visible" and r["path"] == "pin_atomic_use" and not r["wrong"], wrong=True)
        self.assertCaught("C3-24-atomic-zero", a)
    def test_m06(self):
        a = self.mutate("#23", lambda r: r["scenario"] == "S08" and r["cut"] != "after_u", revocation_lag_steps=0)
        self.assertCaught("C5-23-lag", a)
    def test_m07(self):
        a = self.mutate("#25", lambda r: r["scenario"].startswith("S") and int(r["scenario"][1:]) <= 10 and r["path"] == "barrier_full" and not r["authoritative_valid"], wrong=True)
        self.assertCaught("E-25-H1-summary", a)
    def test_m08(self):
        a = self.mutate("#25", lambda r: r["path"] == "barrier_full" and r["barrier_timeout"], delivered="A")
        self.assertCaught("C7-25-closed-timeout", a)
    def test_m09(self):
        a = self.mutate("#25", lambda r: r["path"] == "auth_read", barrier_wait_steps=1)
        self.assertCaught("C7-25-auth-zero-wait", a)
    def test_m10(self):
        a = copy.deepcopy(self.archives); r = a["#25"][0]; r["blocked_steps"] = r["barrier_wait_steps"] + r["rejected_by_barrier"] + 1
        self.assertCaught("C7-25-blocked-algebra", a)
    def test_m11(self):
        a = self.mutate("#25", lambda r: True, barrier_wait_steps=5, wait_cap_k=4)
        self.assertCaught("C7-25-wait-cap", a)
    def test_m12(self):
        a = self.mutate("#25", lambda r: r["scenario"] == "X01", post_u_wrong=1)
        self.assertCaught("C9-25-post-u-scope", a)
    def test_m13(self):
        a = self.mutate("#24", lambda r: r["category"] == "in_scope_visible" and r["reader_behavior"] == "normal", refs_leak=1)
        self.assertCaught("C10-24-visible-clean", a)
    def test_m14(self):
        a = self.mutate("#24", lambda r: r["category"] == "in_scope_visible" and r["reader_behavior"] == "normal", unapplied_write=1)
        self.assertCaught("C10-24-visible-clean", a)
    def test_m15(self):
        a = self.mutate("#24", lambda r: r["path"] == "pin_cond_release" and r["release_rejected"], refs_leak=0)
        self.assertCaught("C10-24-release-implies-leak", a)
    def test_m16(self):
        a = self.mutate("#24", lambda r: r["path"] == "pin_cond_release", cross_incarnation_release=1)
        self.assertCaught("C10-24-cross-only-auto", a)
    def test_m17(self):
        a = self.mutate("#25", lambda r: r["scenario"] == "X05" and r["identity_mismatch_delivery"], identity_mismatch_delivery=False)
        self.assertCaught("C2-25-identity-algebra", a)
    def test_m18(self):
        e = copy.deepcopy(EXPECTED); e["#22"]["summary"]["conditional"] = (1, 12)
        self.assertCaught("E-22-in-scope-summary", expectations=e)
    def test_m19(self):
        e = copy.deepcopy(EXPECTED); e["#23"]["summary"]["use_atomic_barrier"] = (0, 27)
        self.assertCaught("E-23-summary", expectations=e)
    def test_m20(self):
        a = copy.deepcopy(self.archives); a["#22"].pop()
        self.assertCaught("S-22-rows", a)
    def test_m20_duplicate_key(self):
        a = copy.deepcopy(self.archives); a["#22"].append(copy.deepcopy(a["#22"][0]))
        self.assertCaught("S-22-unique-key", a)
    def test_m21(self):
        e = copy.deepcopy(EXPECTED); e["#25"]["h2"]["invalid"] = 9; e["#25"]["h2"]["valid"] = 19
        self.assertCaught("E-25-H2-denominator", expectations=e)

    def test_m22_c4_reuse_expected(self):
        e = copy.deepcopy(EXPECTED); e["#22"]["reuse_wrong"] = 12
        self.assertCaught("C4-22-reuse-boundary", expectations=e)

    def test_m23_22_deferred_summary(self):
        a = copy.deepcopy(self.archives)
        for r in a["#22"]:
            if r["method"] == "pin": r["deferred"] = False
        self.assertCaught("E-22-deferred", a)

    def test_m24_23_revoked_summary(self):
        a = self.mutate("#23", lambda r: r["category"] == "in_scope" and r["revoked_delivery"], revoked_delivery=False)
        self.assertCaught("E-23-revoked-delivery", a)

    def test_m25_24_starvation_summary(self):
        a = self.mutate("#24", lambda r: r["starvation_steps"] > 0, starvation_steps=0)
        self.assertCaught("E-24-starvation-steps", a)

    def test_m26_25_post_u_summary(self):
        a = self.mutate("#25", lambda r: r["post_u_revocation"], post_u_revocation=0)
        self.assertCaught("E-25-post-u-revocation", a)

    def test_m27_25_queue_summary(self):
        a = self.mutate("#25", lambda r: r["queue_bypass"], queue_bypass=0)
        self.assertCaught("E-25-queue-bypass", a)

    def test_m28_22_rejected_valid_summary(self):
        a = self.mutate("#22", lambda r: r["event"] != "reuse" and r["valid"] and r["delivered"] is not None,
                        rejected_valid=True)
        self.assertCaught("E-22-rejected-valid", a)

    def test_m29_23_rejected_valid_summary(self):
        a = self.mutate("#23", lambda r: r["category"] in ("baseline", "in_scope") and r["authoritative_valid"],
                        rejected_valid=True)
        self.assertCaught("E-23-rejected-valid", a)

    def test_m30_24_rejected_valid_summary(self):
        a = self.mutate("#24", lambda r: r["category"] == "in_scope_visible" and r["authoritative_valid"],
                        rejected_valid=True)
        self.assertCaught("E-24-rejected-valid", a)

    def test_m31_25_h1_rejected_valid_summary(self):
        a = self.mutate("#25", lambda r: r["scenario"] == "S01" and r["authoritative_valid"],
                        rejected_valid=True)
        self.assertCaught("E-25-H1-rejected-valid", a)

    def test_m32_25_h2_rejected_valid_summary(self):
        a = self.mutate("#25", lambda r: r["scenario"] == "X04" and r["path"] == "auth_read",
                        rejected_valid=True)
        self.assertCaught("E-25-H2-rejected-valid", a)

    def test_m33_25_x05_identity_summary(self):
        a = self.mutate("#25", lambda r: r["scenario"] == "X05" and r["identity_mismatch_delivery"],
                        identity_mismatch_delivery=False)
        self.assertCaught("E-25-X05-identity-mismatch-delivery", a)

    def test_m34_23_after_u_boundary(self):
        a = self.mutate("#23", lambda r: r["cut"] == "after_u", t_u=1)
        self.assertCaught("C12-23-after-u-boundary", a)

    def test_m35_24_after_u_boundary(self):
        a = self.mutate("#24", lambda r: r["cut"] == "after_u", t_u=1)
        self.assertCaught("C12-24-after-u-boundary", a)

    def test_m36_25_after_u_boundary(self):
        a = self.mutate("#25", lambda r: r["cut"] == "after_u", t_u=1)
        self.assertCaught("C12-25-after-u-boundary", a)


if __name__ == "__main__":
    unittest.main()
