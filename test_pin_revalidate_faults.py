"""Independent oracle and fault-boundary tests for pin-revalidate-faults."""
import json
from pathlib import Path
import re
import tempfile
import unittest
from unittest import mock

from benchmark import pin_revalidate as r15
from benchmark import pin_revalidate_faults as faults
from benchmark import pin_revalidate_faults_capture as capture


ROOT = Path(__file__).parent
PLAN = ROOT / "benchmark" / "pin-revalidate-faults-plan.md"
ARCHIVE = ROOT / "benchmark" / "pin-revalidate-faults-results.jsonl"
FIELDS = (
    "case_id", "path", "scenario", "layer", "cut", "identity_event",
    "grant_event", "delta", "writer_cooperation", "reader_behavior", "t_u",
    "t_u2_actual", "t_effect", "u2_available", "authoritative_valid_at_U",
    "delivered", "payload_match", "wrong_delivery_at_U", "rejected_valid",
    "deferred_writes", "release_rejected", "cross_incarnation_release",
    "refs_leak", "hold_steps", "starvation_steps", "u2_attempts",
    "effect_executed", "consumed_stale", "effect_after_revocation",
    "revalidation_blocked", "false_reject", "u2_wait_steps", "u2_timeout",
    "barrier_timeout_total", "queue_bypass", "revocation_never_visible",
    "revocation_lag_steps", "post_u_revocation", "post_u_wrong", "binding",
    "crash_reader", "release_attempted", "unreleased_on_crash",
    "unapplied_writes",
)


def frozen_expectations():
    text = PLAN.read_text(encoding="utf-8")
    match = re.search(r"```json\n(\{.*\})\n```", text, re.S)
    if not match:
        raise AssertionError("EXPECTATIONS_JSON missing")
    return json.loads(match.group(1))


class PinRevalidateFaultsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = list(faults.run_matrix())
        cls.by_id = {r["case_id"]: r for r in cls.rows}
        cls.expected = frozen_expectations()

    def test_01_shape_order_and_fields(self):
        self.assertEqual(120, len(self.rows))
        self.assertEqual(120, len(self.by_id))
        self.assertEqual(list(FIELDS), self.expected["fields"])
        expected_ids = [f"{s}:{p}:{c}" for p in faults.MPATHS
                        for s in faults.MSCEN for c in faults.CUTS]
        self.assertEqual(expected_ids, [r["case_id"] for r in self.rows])
        self.assertTrue(all(tuple(r) == FIELDS for r in self.rows))

    def test_02_all_120_rows_equal_frozen_oracle(self):
        units = self.expected["units"]
        self.assertEqual(120, len(units))
        actual = [[r[f] for f in FIELDS] for r in self.rows]
        self.assertEqual(units, actual)

    def test_03_r15_shared_cells_preserve_39_fields(self):
        old = {r["case_id"]: r for r in r15.run_all()}
        shared_paths = set(r15.PATHS)
        shared_scen = set(r15.SCEN)
        inherited = FIELDS[:39]
        compared = 0
        for row in faults.run_all():
            if row["path"] in shared_paths and row["scenario"] in shared_scen:
                prior = old[row["case_id"]]
                self.assertEqual([prior[f] for f in inherited],
                                 [row[f] for f in inherited])
                compared += 1
        self.assertEqual(288, compared)

    def test_04_c01_crash_does_not_release(self):
        row = self.by_id["C01:pin_auth_u:after_v"]
        want = {"refs_leak": 1, "unreleased_on_crash": 1,
                "release_attempted": 0, "deferred_writes": 1,
                "starvation_steps": 2, "unapplied_writes": 1,
                "wrong_delivery_at_U": 0, "consumed_stale": 0}
        self.assertEqual(want, {k: row[k] for k in want})

    def test_05_c02_slot_only_crosses_incarnation(self):
        row = self.by_id["C02:pin_revalidate_u2_auth:after_u"]
        want = {"delivered": "A", "cross_incarnation_release": 1,
                "revalidation_blocked": 1, "false_reject": 1,
                "consumed_stale": 0, "refs_leak": 0,
                "release_rejected": 0}
        self.assertEqual(want, {k: row[k] for k in want})
        before = self.by_id["C02:pin_revalidate_u2_auth:before_v"]
        self.assertEqual([0] * 7, [before[k] for k in
            ("refs_leak", "release_rejected", "cross_incarnation_release",
             "hold_steps", "starvation_steps", "release_attempted",
             "unreleased_on_crash")])

    def test_06_x01_and_x06_boundaries(self):
        for path in faults.MPATHS:
            self.assertEqual(3, sum(self.by_id[f"X01:{path}:{c}"]["consumed_stale"]
                                    for c in faults.CUTS))
        auth = [self.by_id[f"X06:pin_revalidate_u2_auth:{c}"] for c in faults.CUTS]
        barrier = [self.by_id[f"X06:pin_revalidate_u2_barrier:{c}"] for c in faults.CUTS]
        self.assertEqual((3, 0), (sum(r["revalidation_blocked"] for r in auth),
                                 sum(r["consumed_stale"] for r in auth)))
        self.assertEqual((3, 1), (sum(r["consumed_stale"] for r in barrier),
                                 sum(r["post_u_wrong"] for r in barrier)))

    def test_07_frozen_aggregate_oracle(self):
        expected = {"wrong_delivery_at_U": 8, "consumed_stale": 40,
                    "effect_after_revocation": 32, "false_reject": 12,
                    "revalidation_blocked": 27, "refs_leak": 24,
                    "release_rejected": 12, "cross_incarnation_release": 8,
                    "deferred_writes": 4, "hold_steps": 80,
                    "starvation_steps": 8, "unreleased_on_crash": 12,
                    "unapplied_writes": 8, "release_attempted": 80,
                    "post_u_wrong": 7}
        self.assertEqual(expected, {k: sum(r[k] for r in self.rows) for k in expected})

    def test_08_archive_is_exact_compact_capture(self):
        archived = ARCHIVE.read_bytes().splitlines()
        expected = [json.dumps(r, sort_keys=True, separators=(",", ":")).encode()
                    for r in self.rows]
        self.assertEqual(expected, archived)

    def test_09_capture_is_atomic_on_short_or_failed_run(self):
        for mode in ("short", "failed"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                target = Path(tmp) / "rows"
                if mode == "short":
                    source = lambda: iter(self.rows[:-1])
                else:
                    def source():
                        yield self.rows[0]
                        raise RuntimeError("injected")
                with mock.patch.object(capture, "run_matrix", source):
                    with self.assertRaises(RuntimeError):
                        capture.capture(target)
                self.assertFalse(target.exists())
                self.assertEqual([], list(Path(tmp).iterdir()))

    def test_10_no_pin_has_no_pin_fault_cost(self):
        keys = ("refs_leak", "unreleased_on_crash", "starvation_steps",
                "unapplied_writes", "cross_incarnation_release",
                "release_rejected", "hold_steps")
        rows = [r for r in self.rows if r["path"] == "no_pin_u2_auth"
                and r["scenario"] in ("C01", "C02")]
        self.assertTrue(all(r[k] == 0 for r in rows for k in keys))


if __name__ == "__main__":
    unittest.main()
