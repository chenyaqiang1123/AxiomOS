import copy
import hashlib
import json
import subprocess
import sys
import unittest
from pathlib import Path

from benchmark.validity_audit import ARCHIVE_SPECS, EXPECTED, audit_archives, load_archive, load_field_orders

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
        consume = subprocess.run(cmd + ["--archives", "#28"], cwd=ROOT, text=True, capture_output=True)
        consume_payload = json.loads(consume.stdout)
        self.assertEqual(0, consume.returncode)
        self.assertEqual({"#28"}, {c["archive"] for c in consume_payload["checks"]})
        pin_revalidate = subprocess.run(cmd + ["--archives", "#35"], cwd=ROOT, text=True, capture_output=True)
        pin_revalidate_payload = json.loads(pin_revalidate.stdout)
        self.assertEqual(0, pin_revalidate.returncode)
        self.assertEqual({"#35"}, {c["archive"] for c in pin_revalidate_payload["checks"]})
        faults = subprocess.run(cmd + ["--archives", "#38"], cwd=ROOT, text=True, capture_output=True)
        faults_payload = json.loads(faults.stdout)
        self.assertEqual(0, faults.returncode)
        self.assertEqual({"#38"}, {c["archive"] for c in faults_payload["checks"]})
        self.assertIn("A-38-35-shared", {c["id"] for c in faults_payload["checks"]})

    def test_read_only_and_injection_sha_unchanged(self):
        before = {a: (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest()) for a,p in self.paths.items()}
        archives = self.mutate("#23", lambda r: True, wrong=True)
        audit_archives(archives)
        after = {a: (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest()) for a,p in self.paths.items()}
        self.assertEqual(before, after)

    def test_c8_is_document_only(self):
        checks = [c for c in audit_archives(self.archives).checks if c.clause == "C8"]
        self.assertEqual(8, len(checks))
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

    def test_m37_30_schema(self):
        a = copy.deepcopy(self.archives); del a["#30"][0]["binding"]
        self.assertCaught("S-30-schema", a)

    def test_m38_30_row_and_unique_key(self):
        a = copy.deepcopy(self.archives); a["#30"].append(copy.deepcopy(a["#30"][0]))
        report = audit_archives(a)
        failed = {c.id for c in report.checks if c.result == "FAIL"}
        self.assertTrue({"S-30-rows", "S-30-unique-key"} <= failed)

    def test_m39_30_h1_denominator(self):
        a = self.mutate("#30", lambda r: r["scenario"] == "S03" and r["path"] == "pin_auto" and not r["authoritative_valid"], authoritative_valid=True)
        self.assertCaught("E-30-H1-denominator", a)

    def test_m40_30_h1_barrier_wait(self):
        a = self.mutate("#30", lambda r: r["path"] == "pin_atomic_barrier" and r["barrier_wait_steps"], barrier_wait_steps=0)
        self.assertCaught("E-30-H1-wait", a)

    def test_m41_30_h2_leak(self):
        a = self.mutate("#30", lambda r: r["refs_leak"], refs_leak=0)
        self.assertCaught("E-30-H2-leak", a)

    def test_m42_30_h2_starvation(self):
        a = self.mutate("#30", lambda r: r["starvation_steps"], starvation_steps=0)
        self.assertCaught("E-30-H2-starvation", a)

    def test_m43_30_post_u(self):
        a = self.mutate("#30", lambda r: r["post_u_wrong"], post_u_wrong=0)
        self.assertCaught("E-30-H2-post-u-wrong", a)

    def test_m44_30_x03(self):
        a = self.mutate("#30", lambda r: r["scenario"] == "X03" and r["barrier_timeout"], barrier_timeout=0)
        self.assertCaught("C7-30-H2c-X03", a)

    def test_m45_30_x05(self):
        a = self.mutate("#30", lambda r: r["scenario"] == "X05" and r["wrong"], wrong=False)
        self.assertCaught("C5-30-H2d-X05", a)

    def test_m46_30_expected_table(self):
        e = copy.deepcopy(EXPECTED); e["#30"]["h2"]["wrong"]["pin_atomic_barrier"] = 0
        self.assertCaught("E-30-H2-wrong", expectations=e)

    def test_m47_30_size_and_sha(self):
        sizes = {"#30": {"bytes": 1, "sha256": "tampered"}}
        report = audit_archives({"#30": self.archives["#30"]}, sizes=sizes)
        failed = {c.id for c in report.checks if c.result == "FAIL"}
        self.assertTrue({"S-30-bytes", "S-30-sha256"} <= failed)

    def test_m48_30_archive_bytes(self):
        data = self.paths["#30"].read_bytes() + b"\n"
        sizes = {"#30": {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}}
        report = audit_archives({"#30": self.archives["#30"]}, sizes=sizes)
        failed = {c.id for c in report.checks if c.result == "FAIL"}
        self.assertTrue({"S-30-bytes", "S-30-sha256"} <= failed)

    def test_m49_28_consumed_stale(self):
        a = self.mutate("#28", lambda r: r["consumed_stale"], consumed_stale=0)
        self.assertCaught("E-28-H1-summary", a)

    def test_m50_28_false_reject(self):
        a = self.mutate("#28", lambda r: r["scenario"] == "X04" and r["false_reject"], false_reject=0)
        self.assertCaught("C1-28-X04-fail-closed", a)

    def test_m51_28_revalidation_blocked(self):
        a = self.mutate("#28", lambda r: r["revalidation_blocked"], revalidation_blocked=0)
        self.assertCaught("E-28-path-totals", a)

    def test_m52_28_row_and_unique_key(self):
        a = copy.deepcopy(self.archives); a["#28"].append(copy.deepcopy(a["#28"][0]))
        report = audit_archives(a)
        failed = {c.id for c in report.checks if c.result == "FAIL"}
        self.assertTrue({"S-28-rows", "S-28-unique-key"} <= failed)

    def test_m53_28_matrix_path(self):
        a = self.mutate("#28", lambda r: r["path"] == "blind_consume", path="unknown")
        self.assertCaught("S-28-matrix", a)

    def test_m54_28_witness_count(self):
        a = self.mutate("#28", lambda r: r["layer"] == "H1" and not r["authoritative_valid_at_U2"], authoritative_valid_at_U2=True)
        self.assertCaught("E-28-H1-U2-witness", a)

    def test_m55_28_x01_boundary(self):
        a = self.mutate("#28", lambda r: r["scenario"] == "X01", post_u2_revocation=0)
        self.assertCaught("C9-28-X01-window", a)

    def test_m56_28_x05_boundary(self):
        a = self.mutate("#28", lambda r: r["scenario"] == "X05" and r["path"] == "revalidate_u2_barrier", wait_steps=1)
        self.assertCaught("C7-28-X05-barrier", a)

    def test_m57_28_x06_boundary(self):
        a = self.mutate("#28", lambda r: r["scenario"] == "X06" and r["path"] == "revalidate_u2_auth_read", revalidation_blocked=0)
        self.assertCaught("C5-28-X06-bypass", a)

    def test_m58_28_expected_path_table(self):
        e = copy.deepcopy(EXPECTED); e["#28"]["total"] = tuple(((6, 5, 0, 0),) + e["#28"]["total"][1:])
        self.assertCaught("E-28-path-totals", expectations=e)

    def test_m59_28_size_and_sha(self):
        report = audit_archives({"#28": self.archives["#28"]}, sizes={"#28": {"bytes": 1, "sha256": "tampered"}})
        failed = {c.id for c in report.checks if c.result == "FAIL"}
        self.assertTrue({"S-28-bytes", "S-28-sha256"} <= failed)

    def test_m60_28_archive_bytes(self):
        data = self.paths["#28"].read_bytes() + b"\n"
        sizes = {"#28": {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}}
        report = audit_archives({"#28": self.archives["#28"]}, sizes=sizes)
        failed = {c.id for c in report.checks if c.result == "FAIL"}
        self.assertTrue({"S-28-bytes", "S-28-sha256"} <= failed)

    def test_m61_35_total(self):
        a = self.mutate("#35", lambda r: r["consumed_stale"], consumed_stale=0)
        self.assertCaught("E-35-overall-totals", a)

    def test_m62_35_h1_path(self):
        a = self.mutate("#35", lambda r: r["layer"] == "H1" and r["path"] == "pin_visible" and r["wrong_delivery_at_U"], wrong_delivery_at_U=0)
        self.assertCaught("E-35-H1-paths", a)

    def test_m63_35_delivered(self):
        a = self.mutate("#35", lambda r: r["delivered"] is None and not r["authoritative_valid_at_U"], delivered="A")
        self.assertCaught("E-35-delivered", a)

    def test_m64_35_x01(self):
        a = self.mutate("#35", lambda r: r["scenario"] == "X01" and r["consumed_stale"], consumed_stale=0)
        self.assertCaught("C9-35-X01-window", a)

    def test_m65_35_x04(self):
        a = self.mutate("#35", lambda r: r["scenario"] == "X04" and r["false_reject"], false_reject=0)
        self.assertCaught("C1-35-X04-fail-closed", a)

    def test_m66_35_x05(self):
        a = self.mutate("#35", lambda r: r["scenario"] == "X05" and r["u2_timeout"], u2_timeout=0)
        self.assertCaught("C7-35-X05-barrier", a)

    def test_m67_35_x06_auth(self):
        a = self.mutate("#35", lambda r: r["scenario"] == "X06" and r["path"] == "pin_revalidate_u2_auth", revalidation_blocked=0)
        self.assertCaught("C5-35-X06-auth-block", a)

    def test_m68_35_x06_barrier(self):
        a = self.mutate("#35", lambda r: r["scenario"] == "X06" and r["path"] == "pin_revalidate_u2_barrier" and r["post_u_wrong"], post_u_wrong=0)
        self.assertCaught("C9-35-X06-barrier-post-u", a)

    def test_m69_35_x03(self):
        a = self.mutate("#35", lambda r: r["scenario"] == "X03" and r["release_rejected"], release_rejected=0)
        self.assertCaught("C10-35-X03-pin-release", a)

    def test_m70_35_row_and_key(self):
        a = copy.deepcopy(self.archives); a["#35"].append(copy.deepcopy(a["#35"][0]))
        failed = self.fail_ids(a)
        self.assertTrue({"S-35-rows", "S-35-unique-key"} <= failed)

    def test_m71_35_matrix(self):
        a = self.mutate("#35", lambda r: True, cut="after_r")
        self.assertCaught("S-35-matrix", a)

    def test_m72_35_size_and_sha(self):
        report = audit_archives({"#35": self.archives["#35"]}, sizes={"#35": {"bytes": 1, "sha256": "tampered"}})
        failed = {c.id for c in report.checks if c.result == "FAIL"}
        self.assertTrue({"S-35-bytes", "S-35-sha256"} <= failed)

    def test_m73_35_expected_table(self):
        e = copy.deepcopy(EXPECTED); e["#35"]["total"] = (19,) + e["#35"]["total"][1:]
        self.assertCaught("E-35-overall-totals", expectations=e)

    def test_m74_35_documented_totals(self):
        text = (ROOT / "research/validity-audit.md").read_text()
        expected = "0 FAIL, 49 NOT_CHECKABLE, and 222 PASS checks (271 total)"
        subset = "0 FAIL, 5 NOT_CHECKABLE, and 28 PASS checks (33 total)"
        self.assertIn(expected, text)
        self.assertIn(subset, text)
        tampered = text.replace("222 PASS", "221 PASS", 1)
        self.assertNotIn(expected, tampered)

    def test_m75_35_h1_auth_separation_direct(self):
        a = self.mutate("#35", lambda r: r["layer"] == "H1" and
                        r["path"] == "no_pin_u2_auth" and r["wrong_delivery_at_U"],
                        wrong_delivery_at_U=0)
        self.assertEqual({"C1-35-U-point-algebra", "C3-35-H1-auth-separation",
                          "E-35-H1-paths", "E-35-H1-totals", "E-35-overall-totals",
                          "H27a-35-controls", "A-38-35-shared"}, self.fail_ids(a))

    def test_m76_35_h1_pin_cost_direct(self):
        a = self.mutate("#35", lambda r: r["layer"] == "H1" and
                        r["path"] == "pin_visible" and r["deferred_writes"],
                        deferred_writes=0)
        self.assertEqual({"C10-35-H1-pin-cost", "E-35-H1-paths", "E-35-H1-totals",
                          "E-35-overall-totals", "H27b-35-pin-visible"}, self.fail_ids(a))

    def test_m77_35_x06_visible_leak_direct(self):
        a = self.mutate("#35", lambda r: r["scenario"] == "X06" and
                        r["path"] == "pin_u2_visible" and r["consumed_stale"],
                        consumed_stale=0)
        self.assertEqual({"C5-35-X06-visible-leak", "E-35-H2-totals",
                          "E-35-overall-totals"}, self.fail_ids(a))

    def test_m78_38_schema(self):
        a = copy.deepcopy(self.archives); del a["#38"][0]["binding"]
        self.assertCaught("S-38-schema", a)

    def test_m79_38_row_key_and_order(self):
        a = copy.deepcopy(self.archives); a["#38"].append(copy.deepcopy(a["#38"][0]))
        failed = self.fail_ids(a)
        self.assertTrue({"S-38-rows", "S-38-unique-key", "S-38-line-order"} <= failed)

    def test_m80_38_matrix_cut(self):
        a = self.mutate("#38", lambda r: True, cut="after_r")
        self.assertCaught("S-38-matrix", a)

    def test_m81_38_line_order(self):
        a = copy.deepcopy(self.archives); a["#38"][0], a["#38"][1] = a["#38"][1], a["#38"][0]
        self.assertCaught("S-38-line-order", a)

    def test_m82_38_size_and_sha(self):
        report = audit_archives({"#38": self.archives["#38"]},
                                sizes={"#38": {"bytes": 1, "sha256": "tampered"}},
                                shared35=self.archives["#35"])
        failed = {c.id for c in report.checks if c.result == "FAIL"}
        self.assertTrue({"S-38-bytes", "S-38-sha256"} <= failed)

    def test_m83_38_total_and_path(self):
        a = self.mutate("#38", lambda r: r["wrong_delivery_at_U"], wrong_delivery_at_U=0)
        failed = self.fail_ids(a)
        self.assertTrue({"E-38-overall-totals", "E-38-path-totals"} <= failed)

    def test_m84_38_h29a_cost(self):
        a = self.mutate("#38", lambda r: r["scenario"] == "S01" and
                        r["path"] == "pin_revalidate_u2_auth", hold_steps=0)
        self.assertCaught("C10-38-H1-pin-cost", a)

    def test_m85_38_h29b_c01(self):
        a = self.mutate("#38", lambda r: r["scenario"] == "C01" and r["refs_leak"], refs_leak=0)
        self.assertCaught("H29b-38-C01-crash-cost", a)

    def test_m86_38_h29b_c02(self):
        a = self.mutate("#38", lambda r: r["scenario"] == "C02" and
                        r["cross_incarnation_release"], cross_incarnation_release=0)
        self.assertCaught("H29b-38-C02-release-cost", a)

    def test_m87_38_h29c_x01(self):
        a = self.mutate("#38", lambda r: r["scenario"] == "X01" and r["consumed_stale"], consumed_stale=0)
        self.assertCaught("H29c-38-X01-window", a)

    def test_m88_38_h29c_x06(self):
        a = self.mutate("#38", lambda r: r["scenario"] == "X06" and
                        r["path"] == "pin_revalidate_u2_auth", revalidation_blocked=0)
        self.assertCaught("H29c-38-X06-boundary", a)

    def test_m89_38_shared_projection(self):
        a = self.mutate("#38", lambda r: r["scenario"] == "S01" and
                        r["path"] == "pin_visible", delta=99)
        self.assertCaught("A-38-35-shared", a)

    def test_m90_38_h29d_aggregate_consistency(self):
        a = self.mutate("#38", lambda r: r["wrong_delivery_at_U"], path="unknown")
        self.assertCaught("H29d-38-aggregate-consistency", a)

    def test_m91_38_post_u_boundary_direct(self):
        a = self.mutate("#38", lambda r: r["post_u_wrong"], post_u_wrong=0)
        self.assertCaught("C9-38-post-u-boundary", a)

    def test_m92_38_delivered_direct(self):
        a = self.mutate("#38", lambda r: r["delivered"] is None, delivered="A")
        self.assertCaught("E-38-delivered", a)

    def test_m93_38_barrier_cost(self):
        a = self.mutate("#38", lambda r: r["case_id"] ==
                        "S05:pin_revalidate_u2_barrier:after_u", u2_wait_steps=0)
        self.assertCaught("C7-38-barrier-cost", a)

    def test_m94_38_barrier_unknown_path(self):
        a = self.mutate("#38", lambda r: r["case_id"] ==
                        "S01:pin_visible:before_v", path="unknown")
        self.assertCaught("C7-38-barrier-cost", a)
        self.assertCaught("S-38-matrix", a)


    def test_46_subset_and_protocol(self):
        proc = subprocess.run([sys.executable, "-m", "benchmark.validity_audit",
                               "--archives", "#46", "--json"], cwd=ROOT, text=True, capture_output=True)
        self.assertEqual(0, proc.returncode, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual({"PASS": 24, "NOT_CHECKABLE": 4}, payload["totals"])
        self.assertEqual({"#46"}, {c["archive"] for c in payload["checks"]})
        self.assertEqual(28, len(payload["checks"]))
        orders = load_field_orders()
        self.assertEqual(44, len(orders["#38"]))
        self.assertEqual(58, len(orders["#46"]))
        self.assertEqual(orders["#38"], orders["#46"][:44])
        old = subprocess.run([sys.executable, "-m", "benchmark.validity_audit",
                              "--archives", "#38", "--json"], cwd=ROOT, text=True, capture_output=True)
        self.assertEqual(0, old.returncode, old.stderr)
        self.assertEqual({"PASS": 22, "NOT_CHECKABLE": 8}, json.loads(old.stdout)["totals"])

    def test_m95_46_schema(self):
        a = copy.deepcopy(self.archives); del a["#46"][0]["lease_expired"]
        self.assertCaught("S-46-schema", a)

    def test_m96_46_extra_row(self):
        a = copy.deepcopy(self.archives); a["#46"].append(copy.deepcopy(a["#46"][0]))
        self.assertTrue({"S-46-rows", "S-46-unique-key", "S-46-matrix"} <= self.fail_ids(a))

    def test_m97_46_missing_row(self):
        a = copy.deepcopy(self.archives); a["#46"].pop()
        self.assertTrue({"S-46-rows", "S-46-matrix", "C16-46-R08-cells"} <= self.fail_ids(a))

    def test_m98_46_unknown_path(self):
        a = self.mutate("#46", lambda r: True, path="unknown")
        self.assertTrue({"S-46-matrix", "E-46-path-totals", "S-46-line-order"} <= self.fail_ids(a))

    def test_m99_46_line_order(self):
        a = copy.deepcopy(self.archives); a["#46"][0], a["#46"][1] = a["#46"][1], a["#46"][0]
        self.assertCaught("S-46-line-order", a)

    def test_m100_46_bytes_sha(self):
        report = audit_archives({"#46": self.archives["#46"]},
                                sizes={"#46": {"bytes": 1, "sha256": "tampered"}})
        self.assertFalse(report.ok)
        self.assertTrue({"S-46-bytes", "S-46-sha256"} <=
                        {c.id for c in report.checks if c.result == "FAIL"})

    def test_m101_46_compatibility_order(self):
        orders = load_field_orders()
        fields = list(orders["#46"]); fields[0], fields[1] = fields[1], fields[0]
        orders["#46"] = fields
        report = audit_archives({"#46": self.archives["#46"]}, field_orders=orders)
        self.assertFalse(report.ok)
        self.assertIn("A-46-38-fields", {c.id for c in report.checks if c.result == "FAIL"})

    def test_m102_46_expected_totals(self):
        e = copy.deepcopy(EXPECTED); e["#46"]["totals"]["recovery_steps"] = 359
        self.assertCaught("E-46-overall-totals", expectations=e)

    def test_m103_46_expected_reclaimed(self):
        e = copy.deepcopy(EXPECTED); e["#46"]["totals"]["refs_reclaimed"] = 71
        self.assertCaught("E-46-overall-totals", expectations=e)

    def test_m104_46_expected_blocked(self):
        e = copy.deepcopy(EXPECTED); e["#46"]["totals"]["reentry_blocked"] = 38
        self.assertCaught("E-46-overall-totals", expectations=e)

    def test_m105_46_expected_leaked(self):
        e = copy.deepcopy(EXPECTED); e["#46"]["leaked_by_scenario"] = (0, 0, 11, 0, 0, 13, 0, 0)
        self.assertCaught("H33d-46-hard-boundaries", expectations=e)

    def test_m106_46_path_redistribution(self):
        a = self.mutate("#46", lambda r: r["scenario"] == "R02" and
                        r["path"] == "pin_revalidate_u2_auth", refs_reclaimed=0)
        next(r for r in a["#46"] if r["scenario"] == "R02" and
             r["path"] == "pin_visible")["refs_reclaimed"] = 2
        self.assertCaught("E-46-path-totals", a)
        self.assertNotIn("E-46-overall-totals", self.fail_ids(a))

    def test_m107_46_h33a(self):
        a = self.mutate("#46", lambda r: r["scenario"] == "R02" and
                        r["path"] == "pin_auth_u", reaper_early_scans=0)
        self.assertCaught("H33a-46-reclamation", a)

    def test_m108_46_h33b(self):
        a = self.mutate("#46", lambda r: r["scenario"] == "R04", reentry_blocked=0)
        self.assertCaught("H33b-46-reentry", a)

    def test_m109_46_h33c(self):
        a = self.mutate("#46", lambda r: r["scenario"] == "R01", recovery_steps=1)
        self.assertCaught("H33c-46-cost", a)

    def test_m110_46_h33d_anchor(self):
        a = self.mutate("#46", lambda r: r["scenario"] == "R06" and
                        r["path"] == "pin_auth_u", reclaim_rejected_identity=0)
        self.assertCaught("H33d-46-hard-boundaries", a)

    def test_m111_46_second_crash(self):
        a = self.mutate("#46", lambda r: r["scenario"] == "R07", post_recovery_crash=0)
        self.assertCaught("C16-46-R07-cells", a)
        self.assertCaught("H33d-46-hard-boundaries", a)

    def test_m112_46_r08_base(self):
        a = self.mutate("#46", lambda r: r["scenario"] == "R08" and
                        r["consumed_stale"], consumed_stale=0)
        self.assertCaught("H33d-46-hard-boundaries", a)

    def test_m113_46_no_pin_attribution(self):
        a = self.mutate("#46", lambda r: r["path"] == "no_pin_u2_auth", refs_leaked_after_recovery=1)
        self.assertCaught("C16-46-no-pin-attribution", a)

    def test_m114_46_reentry_algebra(self):
        a = self.mutate("#46", lambda r: r["scenario"] == "R05", reentry_stale=2)
        self.assertCaught("C16-46-reentry-algebra", a)


    # A30 additions: existing tests above are preserved verbatim.
    def report49(self, rows=None, protocol=None, **kwargs):
        from benchmark.validity_audit import load_protocol49
        return audit_archives({"#49": self.archives["#49"] if rows is None else rows},
                              protocol49=load_protocol49() if protocol is None else protocol, **kwargs)

    def caught49(self, cid, **kwargs):
        report = self.report49(**kwargs)
        self.assertFalse(report.ok)
        self.assertIn(cid, {c.id for c in report.checks if c.result == "FAIL"})

    def protocol49_copy(self):
        from benchmark.validity_audit import load_protocol49
        return load_protocol49()

    def test_49_subset_and_totals(self):
        proc = subprocess.run([sys.executable, "-m", "benchmark.validity_audit",
                               "--archives", "#49", "--json"], cwd=ROOT, text=True, capture_output=True)
        self.assertEqual(0, proc.returncode, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertTrue(data["ok"])
        self.assertEqual({"#49"}, {c["archive"] for c in data["checks"]})
        self.assertEqual({"PASS": 27, "NOT_CHECKABLE": 5}, data["totals"])
        self.assertEqual(32, len(data["checks"]))

    def test_49_missing_protocol_is_not_checkable(self):
        report = audit_archives({"#49": self.archives["#49"]})
        self.assertTrue(report.ok)
        self.assertEqual("NOT_CHECKABLE", next(c.result for c in report.checks
                                               if c.id == "S-49-raw-expectations"))

    def test_49_documented_total(self):
        text = (ROOT / "research/validity-audit.md").read_text()
        self.assertIn("0 FAIL, 54 NOT_CHECKABLE, and 249 PASS checks (303 total)", text)

    def test_m115_49_bytes(self):
        self.caught49("S-49-bytes", sizes={"#49": {"bytes": 130900, "sha256": self.sha["#49"]}})

    def test_m116_49_sha(self):
        self.caught49("S-49-sha256", sizes={"#49": {"bytes": 130899, "sha256": "tampered"}})

    def test_m117_49_missing_row(self):
        self.caught49("S-49-rows", rows=self.archives["#49"][:-1])

    def test_m118_49_schema(self):
        rows = copy.deepcopy(self.archives["#49"]); del rows[0]["write_faults"]
        self.caught49("S-49-schema", rows=rows)

    def test_m119_49_duplicate(self):
        self.caught49("S-49-unique-key", rows=self.archives["#49"] + self.archives["#49"][:1])

    def test_m120_49_order(self):
        rows = list(self.archives["#49"]); rows[0], rows[1] = rows[1], rows[0]
        self.caught49("S-49-matrix-order", rows=rows)

    def test_m121_49_plan_json(self):
        protocol = self.protocol49_copy(); protocol["expectations"]["units"][0][-1] = 1
        self.caught49("S-49-raw-expectations", protocol=protocol)
        self.caught49("S-49-expectations-sha256", protocol=protocol)

    def test_m122_49_expectations_sha(self):
        protocol = self.protocol49_copy(); protocol["expectations_declared_sha256"] = "0" * 64
        self.caught49("S-49-expectations-sha256", protocol=protocol)

    def test_m123_49_config_sha(self):
        protocol = self.protocol49_copy(); protocol["configuration"]["PIN_LEASE_TTL"] = 13
        self.caught49("S-49-config-sha256", protocol=protocol)

    def test_m124_49_totals(self):
        expected = copy.deepcopy(EXPECTED); expected["#49"]["total"] = (64,) + expected["#49"]["total"][1:]
        self.caught49("E-49-overall-totals", expectations=expected)

    def test_m125_49_scenario_redistribution(self):
        rows = copy.deepcopy(self.archives["#49"])
        next(r for r in rows if r["scenario"] == "W02")["recovery_log_rows"] += 1
        next(r for r in rows if r["scenario"] == "W03")["recovery_log_rows"] -= 1
        self.caught49("E-49-scenario-totals", rows=rows)
        self.assertNotIn("E-49-overall-totals", {c.id for c in self.report49(rows=rows).checks if c.result == "FAIL"})

    def test_m126_49_path_redistribution(self):
        rows = copy.deepcopy(self.archives["#49"])
        next(r for r in rows if r["path"] == "pin_auth_u")["recovery_log_rows"] += 1
        next(r for r in rows if r["path"] == "pin_visible")["recovery_log_rows"] -= 1
        self.caught49("E-49-path-totals", rows=rows)
        self.assertNotIn("E-49-overall-totals", {c.id for c in self.report49(rows=rows).checks if c.result == "FAIL"})

    def test_m127_49_fault_point(self):
        rows = self.mutate("#49", lambda r: r["scenario"] == "W02", fault_point="mid_scan")["#49"]
        self.caught49("E-49-fault-points", rows=rows)

    def test_m128_49_h34_classification(self):
        protocol = self.protocol49_copy(); protocol["hypotheses"]["H34a"] = "可经验证伪假设"
        self.caught49("H34-49-classification", protocol=protocol)

    def test_m129_49_behavior_signature(self):
        rows = self.mutate("#49", lambda r: True, recovery_steps=99)["#49"]
        self.caught49("H34d-49-observation-units", rows=rows)

    def test_m130_49_deduplicated_rows(self):
        rows = self.mutate("#49", lambda r: True, t_u=99)["#49"]
        self.caught49("H34d-49-observation-units", rows=rows)

    def test_m131_49_log_accounting(self):
        rows = self.mutate("#49", lambda r: r["write_faults"], recovery_log_gaps=0)["#49"]
        self.caught49("H34b-49-log-accounting", rows=rows)

    def test_m132_49_w03(self):
        rows = self.mutate("#49", lambda r: r["scenario"] == "W03" and r["path"] == "pin_auth_u",
                           refs_leaked_after_recovery=0)["#49"]
        self.caught49("H34bc-49-W03-cells", rows=rows)

    def test_m133_49_w04(self):
        rows = self.mutate("#49", lambda r: r["scenario"] == "W04" and r["path"] == "pin_auth_u",
                           post_fault_scans=0)["#49"]
        self.caught49("H34bc-49-W04-cells", rows=rows)

    def test_m134_49_w05(self):
        rows = self.mutate("#49", lambda r: r["scenario"] == "W05" and r["path"] == "pin_auth_u",
                           reclaim_empty=0)["#49"]
        self.caught49("H34bc-49-W05-cells", rows=rows)

    def test_m135_49_w06(self):
        rows = self.mutate("#49", lambda r: r["scenario"] == "W06" and r["path"] == "pin_auth_u",
                           lease_ref_mismatch=0)["#49"]
        self.caught49("H34bc-49-W06-cells", rows=rows)

    def test_m136_49_no_pin(self):
        rows = self.mutate("#49", lambda r: r["scenario"] == "W03" and r["path"] == "no_pin_u2_auth",
                           write_faults=1)["#49"]
        self.caught49("H34d-49-no-pin-inert", rows=rows)

    def test_m137_49_compatibility(self):
        orders = load_field_orders(include49=True)
        fields = list(orders["#49"]); fields[0], fields[1] = fields[1], fields[0]
        orders["#49"] = fields
        self.caught49("A-49-compatible-fields", field_orders=orders)

    def test_m138_49_protected_sha(self):
        protocol = self.protocol49_copy()
        protocol["protected_actual"]["benchmark/pin_revalidate_recovery.py"] = "0" * 64
        self.caught49("S-49-protected-sha256", protocol=protocol)

    def test_m139_49_protected_paths(self):
        protocol = self.protocol49_copy()
        del protocol["configuration"]["PROTECTED_SHA256"]["benchmark/pin_revalidate_recovery.py"]
        self.caught49("S-49-protected-sha256", protocol=protocol)

    def test_m140_49_value_type(self):
        rows = self.mutate("#49", lambda r: True, effect_executed=True)["#49"]
        self.caught49("S-49-raw-expectations", rows=rows)

    def test_m141_49_plan_fields(self):
        protocol = self.protocol49_copy()
        fields = protocol["expectations"]["fields"]; fields[0], fields[1] = fields[1], fields[0]
        self.caught49("S-49-raw-expectations", protocol=protocol)

    def test_m142_49_config_declared(self):
        protocol = self.protocol49_copy(); protocol["config_declared_sha256"] = "0" * 64
        self.caught49("S-49-config-sha256", protocol=protocol)

    def test_m143_49_guard(self):
        rows = self.mutate("#49", lambda r: True, consumed_stale=1)["#49"]
        self.caught49("H34a-49-guard", rows=rows)

    def test_m144_49_delivered(self):
        rows = self.mutate("#49", lambda r: True, delivered="B")["#49"]
        self.caught49("E-49-delivered", rows=rows)

    def test_m145_49_costs(self):
        rows = self.mutate("#49", lambda r: True, lease_expired=0)["#49"]
        self.caught49("E-49-costs", rows=rows)

    def test_m146_49_w02(self):
        rows = self.mutate("#49", lambda r: r["scenario"] == "W02", recovery_anomalies=0)["#49"]
        self.caught49("H34bc-49-W02-cells", rows=rows)


if __name__ == "__main__":
    unittest.main()
