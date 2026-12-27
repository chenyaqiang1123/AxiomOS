"""Independent schedule oracle and evidence checks for lease-scope."""
from itertools import product
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from benchmark import lease_scope as experiment
from benchmark import lease_scope_capture as capture


class LeaseScopeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.archive = Path(experiment.__file__).with_name("lease-scope-results.jsonl")
        cls.rows = [json.loads(line) for line in cls.archive.read_bytes().splitlines()]
        cls.index = {(r["path"], r["scenario"], r["cut"]): r for r in cls.rows}

    def test_matrix_and_byte_reproduction(self):
        paths = ("once", "recheck", "snapshot", "pin", "use_atomic", "use_atomic_barrier")
        scenarios = tuple([f"S{i:02d}" for i in range(1, 13)] + [f"X{i:02d}" for i in range(1, 4)])
        cuts = ("before_v", "after_v", "after_r", "after_u")
        self.assertEqual(len(self.rows), 360)
        self.assertEqual(set(self.index), set(product(paths, scenarios, cuts)))
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "rows"
            capture.capture(output)
            self.assertEqual(output.read_bytes(), self.archive.read_bytes())
            with self.assertRaises(FileExistsError): capture.capture(output)

    def test_capture_aborts_without_publishing(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "rows"
            for fake in ([{}], [{}] * 361, [{"x": "z" * 1048576}] * 360):
                with patch.object(capture, "run", return_value=fake):
                    with self.assertRaises(RuntimeError): capture.capture(output)
                self.assertFalse(output.exists())

    def test_independent_schedule_oracle(self):
        # Deliberately does not use experiment's scenario/final-state constants.
        identity = {
          "S01": ("A",1,7,0), "S02": ("A",1,7,1), "S03": ("A",2,8,0),
          "S04": ("B",2,8,0), "S05": None, "S06": ("A",1,7,0),
          "S07": ("A",1,7,0), "S08": ("A",1,7,0), "S09": ("A",1,7,0),
          "S10": ("A",2,8,0), "S11": ("A",1,7,0), "S12": ("A",1,7,1),
          "X01": ("B",2,7,0), "X02": ("B",2,8,0), "X03": ("B",2,8,0)}
        invalid_grant = {"S06", "S07", "S08", "S09", "S10", "S11"}
        expired = {"S06", "S10"}
        revoked_now = {"S07", "S11"}
        revoked_later = {"S08": 1, "S09": 2}
        identity_writes = {"S02", "S03", "S04", "S05", "S10", "S12", "X01", "X02", "X03"}
        base = ("A",1,7,0)
        def guard_result(sid, applied):
            if not applied:
                return "A"
            current = identity[sid]
            identity_matches = (current is not None and current[:3] == base[:3]) or sid == "X02"
            visible_grant = sid not in expired | revoked_now
            return current[0] if identity_matches and visible_grant else None
        for (path, sid, cut), row in self.index.items():
            pinned = path == "pin" and cut in ("after_v", "after_r") and sid in identity_writes and sid != "X03"
            before_u = cut != "after_u" and not pinned
            expected_identity = identity[sid] if before_u else base
            self.assertEqual(tuple(row["observed_identity"]) if row["observed_identity"] else None, expected_identity)
            valid_identity = expected_identity is not None and expected_identity[:3] == base[:3]
            valid_grant = not (before_u and sid in invalid_grant)
            expected_valid = valid_identity and valid_grant
            self.assertEqual(row["authoritative_valid"], expected_valid)
            at_validation = cut == "before_v"
            passed = guard_result(sid, at_validation)
            if path == "pin" and at_validation and identity[sid] is not None and identity[sid][:3] != base[:3]:
                passed = None
            initially_passed = passed is not None
            if path == "recheck" and passed is not None:
                passed = guard_result(sid, cut in ("before_v", "after_v"))
            if path in ("use_atomic", "use_atomic_barrier"):
                expected_delivery = guard_result(sid, before_u)
            elif passed is None:
                expected_delivery = None
            elif path == "snapshot":
                expected_delivery = guard_result(sid, at_validation)
            else:
                expected_delivery = expected_identity[0] if expected_identity else None
            expected_wrong = expected_delivery is not None and (not expected_valid or expected_delivery != "A")
            mismatch = expected_identity is None or expected_identity[:3] != base[:3]
            g1 = ["G1", 1, 7, 1, 10, 0, 0, "object_ref"]
            expected_grants = [g1]
            if before_u:
                if sid in expired:
                    g1[4] = 0
                if sid in revoked_now:
                    g1[5:7] = [1, 1]
                if sid in revoked_later:
                    g1[5] = 1
                if sid == "S12":
                    g1[5:7] = [1, 1]
                    expected_grants.append(["G2", 1, 7, 1, 20, 0, 0, "object_ref"])
                if sid == "X02":
                    g1[7] = "slot_only"
            self.assertEqual(row["observed_grant"], expected_grants)
            self.assertEqual(row["delivered"], expected_delivery, row["case_id"])
            self.assertEqual(row["payload_match"], expected_delivery == "A")
            self.assertEqual(row["wrong"], expected_wrong)
            self.assertEqual(row["rejected_valid"], expected_valid and expected_delivery is None)
            self.assertEqual(row["revoked_delivery"], expected_wrong and not mismatch and sid in revoked_now | set(revoked_later))
            self.assertEqual(row["expired_delivery"], expected_wrong and not mismatch and sid in expired)
            self.assertEqual(row["identity_mismatch_delivery"], expected_delivery is not None and mismatch)
            self.assertEqual(row["deferred_writes"], int(pinned))
            expected_lag = revoked_later.get(sid, 0) if before_u else 0
            self.assertEqual(row["revocation_lag_steps"], expected_lag)
            self.assertEqual(row["guard_selects"], 2 if path in ("use_atomic", "use_atomic_barrier") or
                             (path == "recheck" and initially_passed) else 1)
            self.assertEqual(row["refs_leak"], 0)

    def test_preregistered_core_observations(self):
        for path in ("once", "recheck", "snapshot", "pin"):
            self.assertTrue(any(self.index[path, sid, cut]["wrong"]
                                for sid in ("S06", "S07", "S08") for cut in ("before_v", "after_v", "after_r")))
        self.assertTrue(any(self.index["use_atomic", sid, cut]["wrong"]
                            for sid in ("S08", "S09") for cut in ("before_v", "after_v", "after_r")))
        barrier_counterexamples = [r["case_id"] for r in self.rows
            if r["path"] == "use_atomic_barrier" and r["category"] != "out_of_scope" and r["wrong"]]
        self.assertEqual(barrier_counterexamples, [
            "S08:use_atomic_barrier:before_v", "S08:use_atomic_barrier:after_v",
            "S08:use_atomic_barrier:after_r", "S09:use_atomic_barrier:before_v",
            "S09:use_atomic_barrier:after_v", "S09:use_atomic_barrier:after_r"])
        self.assertTrue(self.index["pin", "X03", "after_v"]["wrong"])
        self.assertTrue(self.index["use_atomic_barrier", "X02", "before_v"]["wrong"])


if __name__ == "__main__": unittest.main()
