"""Regression and independent checks for intermediate prefix recovery."""
from contextlib import ExitStack
import json
from pathlib import Path
import unittest

from benchmark import prefix_resume as pr


class ResumeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = Path(pr.__file__).with_name("prefix-resume-results.jsonl")
        cls.rows = [json.loads(line) for line in path.read_text().splitlines()]

    def select(self, method, event):
        return [r for r in self.rows if r["method"] == method and r["event"] == event]

    def test_evidence(self):
        self.assertEqual(len(self.rows), 312)
        self.assertEqual(self.rows, list(pr.run()))
        dimensions = {(r["n"], r["cut"], r["event"], r["method"]) for r in self.rows}
        self.assertEqual(len(dimensions), 312)

    def test_oracle_and_errors(self):
        valid = {"same", "tail", "unrelated", "lost_receipt", "migrated"}
        invalid = {"scope", "token", "image", "adapter", "evicted", "rebound", "last"}
        failures = {"full": set(), "suffix": invalid - {"adapter", "last"},
                    "identity": {"evicted", "rebound"}, "guarded": set()}
        for method, expected in failures.items():
            for event in valid | invalid:
                rows = self.select(method, event)
                self.assertEqual(len(rows), 6)
                for r in rows:
                    self.assertEqual(r["valid"], event in valid)
                    self.assertEqual(r["accepted"], event in valid | expected)
                    self.assertEqual(r["false_accept"], event in expected)
                    self.assertFalse(r["false_reject"])

    def test_generation_reuse_outside_contract(self):
        for method in ("full", "suffix", "identity", "guarded"):
            rows = self.select(method, "reused_generation")
            self.assertEqual(len(rows), 6)
            for r in rows:
                self.assertFalse(r["valid"])
                self.assertEqual(r["false_accept"], method != "full")

    def test_clean_cost_and_setup(self):
        for r in self.select("full", "same"):
            self.assertEqual((r["queries"], r["payload"]), (4, 16*r["n"]))
        for r in self.select("guarded", "same"):
            n, cut = r["n"], r["cut"]
            self.assertEqual(r["queries"], 8)
            self.assertEqual(r["payload"], 16*(n-cut) + 32)
            if n >= 64:
                self.assertLessEqual(5*r["payload"], 3*16*n)
                self.assertEqual(5*(r["payload"]+80) <= 3*16*n, (n, cut) != (64, 32))

    def test_fallback_cost(self):
        for event in ("migrated", "unrelated"):
            for r in self.select("guarded", event):
                self.assertTrue(r["fallback"])
                self.assertEqual((r["payload"], r["queries"]), (16*r["n"]+32, 8))
        for method in ("suffix", "identity", "guarded"):
            for r in self.select(method, "lost_receipt"):
                self.assertTrue(r["fallback"])
                self.assertEqual((r["payload"], r["queries"]), (16*r["n"], 4))

    def test_accounting(self):
        for r in self.rows:
            self.assertEqual(r["rows"], r["n"] - r["start"] -
                             int(r["event"] == "last" or
                                 (r["start"] == 0 and
                                  r["event"] in ("evicted", "reused_generation"))))
            self.assertEqual(r["identities"], r["n"] + (
                r["n"]-r["cut"] if r["method"] == "suffix" and r["start"] else 0))
            self.assertEqual(r["payload"], 16*r["rows"] + 8*r["generations"])

    def test_incomplete_tail(self):
        request = pr.Request(tuple(range(66)))
        self.assertEqual(len(list(request.blocks())), 16)
        self.assertEqual(len(list(pr.Request(tuple(range(68))).blocks())), 17)

    def test_wrong_cut_falls_back(self):
        with ExitStack() as stack:
            db = pr.Directory(stack, list(range(1, 17)))
            receipt = pr.Receipt(7, 8, db.generations())
            for method in ("suffix", "identity", "guarded"):
                result = pr.decision(db, method, receipt, 8, list(range(1, 17)), [], {})
                self.assertTrue(result["fallback"])
                self.assertTrue(result["accepted"])

    def test_duplicate_slot_cannot_cover_gap(self):
        with ExitStack() as stack:
            db = pr.Directory(stack, list(range(1, 17)))
            db.parts[1].execute("DELETE FROM slots WHERE pos=1")
            db.parts[1].execute("INSERT INTO slots VALUES(0,1)")
            result = pr.decision(db, "full", None, 8, list(range(1, 17)), [], {})
            self.assertEqual(result["rows"], 16)
            self.assertFalse(result["accepted"])

    def test_actual_select_count(self):
        for method, expected in (("full", 4), ("guarded", 8)):
            with ExitStack() as stack:
                entries = list(range(1, 17))
                db = pr.Directory(stack, entries)
                receipt = pr.Receipt(8, 8, db.generations())
                log = []
                for part in db.parts:
                    part.set_trace_callback(log.append)
                result = pr.decision(db, method, receipt, 8, entries, [], {})
                self.assertEqual(len(log), expected)
                self.assertEqual(result["queries"], len(log))
