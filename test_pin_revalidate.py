"""Independent oracle and mutation checks for pin-revalidate evidence."""
import json
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

from benchmark import pin_revalidate as experiment
from benchmark import pin_revalidate_capture as capture

FIELDS = (
    "delivered", "wrong_delivery_at_U", "effect_executed", "consumed_stale",
    "effect_after_revocation", "false_reject", "revalidation_blocked",
    "refs_leak", "release_rejected", "deferred_writes", "hold_steps",
    "u2_wait_steps", "u2_timeout", "post_u_wrong",
)
TOTALS = {
    "wrong_delivery_at_U": 20, "consumed_stale": 80,
    "effect_after_revocation": 68, "false_reject": 33,
    "revalidation_blocked": 35, "refs_leak": 12,
    "release_rejected": 12, "deferred_writes": 8, "hold_steps": 144,
    "u2_wait_steps": 8, "u2_timeout": 4, "post_u_wrong": 16,
}


def load_expectations():
    plan = Path(experiment.__file__).with_name("pin-revalidate-plan.md").read_text()
    blocks = re.findall(r"```json\n(.*?)\n```", plan, re.DOTALL)
    if len(blocks) != 1:
        raise AssertionError("plan must contain exactly one JSON oracle")
    return json.loads(blocks[0])


def tuple_for(row):
    values = dict(row)
    values["delivered"] = "A" if row["delivered"] == "A" else "N"
    return [values[name] for name in FIELDS]


class PinRevalidateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.expect = load_expectations()
        cls.archive = Path(experiment.__file__).with_name("pin-revalidate-results.jsonl")
        cls.rows = [json.loads(line) for line in cls.archive.read_text().splitlines()]
        cls.index = {
            "%s|%s|%s" % (row["path"], row["scenario"], row["cut"]): row
            for row in cls.rows
        }

    def test_full_frozen_oracle(self):
        self.assertEqual(self.expect["schema"], "pin_revalidate.unit_expectations.v1")
        self.assertEqual(self.expect["unit_fields"], list(FIELDS))
        self.assertEqual(len(self.rows), self.expect["row_count"])
        self.assertEqual(set(self.index), set(self.expect["units"]))
        for key, expected in self.expect["units"].items():
            self.assertEqual(tuple_for(self.index[key]), expected, key)

    def test_matrix_order_and_schema(self):
        keys = [(r["path"], r["scenario"], r["cut"]) for r in self.rows]
        expected = [(p, s, c) for p in self.expect["paths"]
                    for s in self.expect["scenarios"] for c in self.expect["cuts"]]
        self.assertEqual(keys, expected)
        self.assertEqual(len({r["case_id"] for r in self.rows}), 288)

    def test_preregistered_totals(self):
        for field, expected in TOTALS.items():
            self.assertEqual(sum(r[field] for r in self.rows), expected, field)

    def test_h27_boundaries_and_pin_cost(self):
        for path in ("pin_revalidate_u2_auth", "pin_revalidate_u2_barrier"):
            h1 = [r for r in self.rows if r["path"] == path and r["layer"] == "H1"]
            self.assertEqual(sum(r["wrong_delivery_at_U"] for r in h1), 0)
            self.assertEqual(sum(r["consumed_stale"] for r in h1), 0)
            self.assertEqual(sum(r["deferred_writes"] for r in h1), 2)
            self.assertEqual(sum(r["hold_steps"] for r in h1), 18)
        for path in self.expect["paths"]:
            x01 = [r for r in self.rows if r["path"] == path and r["scenario"] == "X01"]
            self.assertEqual(sum(r["consumed_stale"] for r in x01), 3)

    def test_capture_is_byte_reproducible_and_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "rows"
            capture.capture(target)
            self.assertEqual(target.read_bytes(), self.archive.read_bytes())
            with self.assertRaises(FileExistsError):
                capture.capture(target)

    def test_short_long_and_failed_capture_never_publish(self):
        bad_runs = ([{}], [{}] * 289)
        for rows in bad_runs:
            with tempfile.TemporaryDirectory() as directory, patch.object(capture, "run_all", return_value=rows):
                target = Path(directory) / "rows"
                with self.assertRaises(RuntimeError):
                    capture.capture(target)
                self.assertFalse(target.exists())
        def failure():
            yield {}
            raise ValueError("injected")
        with tempfile.TemporaryDirectory() as directory, patch.object(capture, "run_all", return_value=failure()):
            target = Path(directory) / "rows"
            with self.assertRaises(ValueError):
                capture.capture(target)
            self.assertFalse(target.exists())

    def test_mutations_are_detected(self):
        key = "pin_revalidate_u2_auth|X01|after_u"
        mutated = list(self.expect["units"][key])
        mutated[3] ^= 1
        self.assertNotEqual(tuple_for(self.index[key]), mutated)
        reordered = list(reversed(self.rows))
        self.assertNotEqual(
            [(r["path"], r["scenario"], r["cut"]) for r in reordered],
            [(r["path"], r["scenario"], r["cut"]) for r in self.rows],
        )
        x06 = self.index["pin_revalidate_u2_barrier|X06|after_u"]
        self.assertEqual((x06["consumed_stale"], x06["post_u_wrong"]), (1, 1))
        x03 = self.index["pin_visible|X03|after_u"]
        self.assertEqual((x03["refs_leak"], x03["release_rejected"]), (1, 1))


if __name__ == "__main__":
    unittest.main()
