"""Independent expectations for the finite state-boundary controls."""
import json
from math import comb
from pathlib import Path
import unittest

from benchmark import state_boundaries as b


class Boundaries(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = b.run()

    def test_archive(self):
        path = Path(b.__file__).with_name("boundaries-results.json")
        self.assertEqual(self.data, json.loads(path.read_text(encoding="utf-8")))

    def test_full_identity(self):
        expected = dict(same=3, first=0, middle=1, adapter=0, image=1,
                        scope=0, tail=3, filled=3)
        for name, blocks in expected.items():
            for policy in ("prefix", "independent"):
                self.assertEqual(self.data["cache"]["full"][name][policy],
                                 dict(hits=32*blocks, wrong_kv=0,
                                      wrong_scope=0, missed_valid=0))

    def test_tail_is_not_published(self):
        for seed in range(32):
            base, variants = b.cases(seed)
            first = list(b.keys(base))
            filled = list(b.keys(variants["filled"]))
            self.assertEqual(len(first), 3)
            self.assertEqual(len(filled), 4)
            self.assertEqual(first, filled[:3])
            self.assertNotIn(filled[3], first)

    def test_parent_counterexamples(self):
        for case, blocks in (("first", 2), ("middle", 1), ("image", 1)):
            counts = self.data["cache"]["parent"][case]
            self.assertEqual(counts["independent"]["wrong_kv"], 32*blocks)
            self.assertEqual(counts["prefix"]["wrong_kv"], 0)
        scope = self.data["cache"]["parent"]["scope"]
        self.assertEqual(scope["independent"]["wrong_scope"], 64)
        self.assertEqual(scope["prefix"]["wrong_scope"], 0)

    def test_authorization_is_independent(self):
        req, variants = b.cases(0)
        self.assertEqual(list(b.states(req)), list(b.states(variants["scope"])))
        for counts in self.data["cache"]["scope"]["scope"].values():
            self.assertEqual((counts["wrong_scope"], counts["wrong_kv"]), (96, 0))

    def test_other_omissions(self):
        for field, case, blocks in (("tokens", "first", 3), ("tokens", "middle", 2),
                                    ("image", "image", 2), ("adapter", "adapter", 3)):
            for counts in self.data["cache"][field][case].values():
                self.assertEqual(counts["wrong_kv"], 32*blocks)

    def test_loss_counts(self):
        # Lose at most one member of each of k chosen primary/peer pairs.
        for far, n in (("0", 4), ("2", 16), ("4", 4)):
            row = self.data["placements"][far]
            self.assertEqual(row["placements"], n)
            self.assertEqual(row["trials"], [n*comb(8, k) for k in range(9)])
            self.assertEqual(row["kept110"], [n*comb(4, k)*2**k for k in range(9)])
            self.assertEqual(row["domain_trials"], 2*n)
            self.assertEqual(row["domain_ok"], 2*n if far == "4" else 0)

    def test_readiness_reversal(self):
        for t, node_steps in (("1/3", [110, 100]), ("3/1", [100, 110]),
                              ("2/2", [100, 100])):
            paths = self.data["timeline"][t]
            self.assertEqual([paths[p][1]["recovered_step"]["node0"]
                              for p in ("near", "far")], node_steps)
            for p in paths:
                self.assertEqual(paths[p][3]["recovered_step"]["domain_A"],
                                 110 if p == "far" else 100)
        partial = self.data["timeline"]["1/3"]["mixed"][1]
        self.assertEqual(len(partial["peers_ready"]), 2)
        self.assertEqual(partial["recovered_step"]["domain_B"], 100)

    def test_cloud_commit(self):
        for paths in self.data["timeline"].values():
            for rows in paths.values():
                pending = rows[4]["recovered_step"]
                self.assertEqual(rows[4]["uploaded"], 3)
                self.assertEqual(pending["cluster"], 100)
                self.assertIsNone(pending["cluster_old_deleted"])
                self.assertEqual(pending["cloud_only"], 110)
                done = rows[5]["recovered_step"]
                self.assertEqual(done["cluster"], 110)
                self.assertIsNone(done["cluster_and_cloud"])
