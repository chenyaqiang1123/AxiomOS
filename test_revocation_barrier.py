"""Independent schedule oracle and evidence checks for revocation-barrier."""
from itertools import product
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from benchmark import revocation_barrier as experiment
from benchmark import revocation_barrier_capture as capture


class RevocationBarrierTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.archive = Path(experiment.__file__).with_name("revocation-barrier-results.jsonl")
        cls.rows = [json.loads(line) for line in cls.archive.read_bytes().splitlines()]
        cls.index = {(r["path"], r["scenario"], r["cut"]): r for r in cls.rows}

    def test_matrix_and_byte_reproduction(self):
        paths = ("use_atomic", "barrier_partial", "barrier_full",
                 "barrier_full_open", "auth_read", "auth_epoch")
        scenarios = tuple([f"S{i:02d}" for i in range(1, 12)] +
                          [f"X{i:02d}" for i in range(1, 7)])
        cuts = ("before_v", "after_v", "after_r", "after_u")
        self.assertEqual(len(self.rows), 408)
        self.assertEqual(len(self.index), 408)
        self.assertEqual(list(self.index), list(product(paths, scenarios, cuts)))
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "rows"
            capture.capture(output)
            self.assertEqual(output.read_bytes(), self.archive.read_bytes())
            with self.assertRaises(FileExistsError):
                capture.capture(output)

    def test_capture_aborts_without_publishing(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "rows"
            for fake in ([{}], [{}] * 409, [{"x": "z" * 1048576}] * 408):
                with patch.object(capture, "run", return_value=fake):
                    with self.assertRaises(RuntimeError):
                        capture.capture(output)
                self.assertFalse(output.exists())

    def test_independent_schedule_oracle(self):
        # Hard-coded independently of experiment.SCENARIOS/PATHS/EXPECTED.
        schedule = {
          "S01": ("none", "valid", 0, 4, "cooperative"),
          "S02": ("recreate", "valid", 0, 4, "cooperative"),
          "S03": ("rebind", "valid", 0, 4, "cooperative"),
          "S04": ("delete", "valid", 0, 4, "cooperative"),
          "S05": ("none", "expired", 0, 4, "cooperative"),
          "S06": ("none", "revoked", 0, 4, "cooperative"),
          "S07": ("none", "reissued", 0, 4, "cooperative"),
          "S08": ("none", "revoked", 1, 4, "cooperative"),
          "S09": ("none", "revoked", 2, 4, "cooperative"),
          "S10": ("move", "revoked", 3, 4, "cooperative"),
          "S11": ("none", "revoked", 3, 2, "cooperative"),
          "X01": ("none", "future_revoke", 1, 4, "cooperative"),
          "X02": ("none", "post_u_revoke", 0, 4, "cooperative"),
          "X03": ("none", "revoked", 1, 4, "uncooperative"),
          "X04": ("none", "other_revoke", 3, 2, "cooperative"),
          "X05": ("rebind", "slot_only", 0, 4, "cooperative"),
          "X06": ("reuse", "valid", 0, 4, "cooperative"),
        }
        changed_identity = {
          "S02": ("A",2,8,0), "S03": ("B",2,8,0), "S04": None,
          "S10": ("A",1,7,1), "X05": ("B",2,8,0), "X06": ("B",2,7,0)}
        invalid_when_applied = {"S02","S03","S04","S05","S06","S08","S09",
                                "S10","S11","X03","X05","X06"}
        visible_wrong = {"S08","S09","S10","S11","X03"}
        for (path, sid, cut), row in self.index.items():
            identity, grant, delta, cap, cooperation = schedule[sid]
            applied = cut != "after_u" and sid not in ("X01", "X02")
            observed = changed_identity.get(sid, ("A",1,7,0)) if applied else ("A",1,7,0)
            authoritative = not (applied and sid in invalid_when_applied)
            queued = applied and sid in {"S08","S09","S10","S11","X04"}
            full = path in ("barrier_full", "barrier_full_open")
            wait = min(delta, cap) if full and queued else 0
            timeout = int(full and queued and delta > cap)
            rejected = int(path == "barrier_full" and timeout)
            if rejected:
                delivered = None
            elif applied and sid == "X05":
                delivered = "B"
            elif applied and sid in {"S02","S03","S04","S05","S06","X06"}:
                delivered = None
            elif applied and sid in visible_wrong:
                fixed = full and sid in {"S08","S09","S10"}
                authoritative_path = path in ("auth_read", "auth_epoch")
                delivered = None if fixed or authoritative_path else "A"
            else:
                delivered = "A"
            wrong = delivered is not None and (not authoritative or delivered != "A")
            mismatch = observed is None or observed[:3] != ("A",1,7)
            expected_numeric = {
              "delta": delta, "wait_cap_k": cap, "t_u": (1 if cut != "after_u" else 0) + wait,
              "authoritative_valid": authoritative, "payload_match": delivered == "A",
              "wrong": wrong, "rejected_valid": authoritative and delivered is None,
              "missing": observed is None,
              "revoked_delivery": wrong and not mismatch and grant == "revoked",
              "expired_delivery": wrong and not mismatch and grant == "expired",
              "identity_mismatch_delivery": delivered is not None and mismatch,
              "barrier_wait_steps": wait, "blocked_steps": wait + rejected,
              "barrier_timeout": timeout, "rejected_by_barrier": rejected,
              "queue_bypass": int(sid == "X03"),
              "revocation_never_visible": int(sid == "X03"),
              "revocation_lag_steps": (-1 if sid == "X03" else
                delta if grant in {"revoked","future_revoke","post_u_revoke"} else 0),
              "other_queue_converged": int(sid == "X04"),
              "post_u_revocation": int(sid in ("X01","X02")),
              "post_u_wrong": int(sid == "X02" and delivered is not None),
              "refs_leak": 0,
            }
            self.assertEqual(tuple(row["observed_identity"]) if row["observed_identity"] else None,
                             observed, row["case_id"])
            self.assertEqual(row["delivered"], delivered, row["case_id"])
            self.assertEqual(row["writer_cooperation"], cooperation)
            for field, expected in expected_numeric.items():
                self.assertEqual(row[field], expected, (row["case_id"], field))

    def test_preregistered_layer_totals(self):
        expected = {
          "use_atomic": ((9,0,0,0,0),(9,0,0,0,0)),
          "barrier_partial": ((9,0,0,0,0),(9,0,0,0,0)),
          "barrier_full": ((0,0,18,0,0),(6,3,12,6,6)),
          "barrier_full_open": ((0,0,18,0,0),(9,0,12,6,0)),
          "auth_read": ((0,0,0,0,0),(3,0,0,0,0)),
          "auth_epoch": ((0,0,0,0,0),(3,0,0,0,0)),
        }
        for path, layers in expected.items():
            for prefix, totals in zip(("H1/", "H2/"), layers):
                rows = [r for r in self.rows if r["path"] == path and
                        r["category"].startswith(prefix)]
                actual = tuple(sum(r[k] for r in rows) for k in
                    ("wrong","rejected_valid","barrier_wait_steps",
                     "barrier_timeout","rejected_by_barrier"))
                self.assertEqual(actual, totals)


if __name__ == "__main__":
    unittest.main()
