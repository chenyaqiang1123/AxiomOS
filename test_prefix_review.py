"""Post-review routing, injection integrity and request boundaries."""
from contextlib import ExitStack
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from benchmark import prefix_resume as p, prefix_review


class PrefixReview(unittest.TestCase):
    def test_negative_coverage(self):
        r = prefix_review.review()
        path = Path(p.__file__).with_name("prefix-review.json")
        self.assertEqual(json.loads(path.read_bytes()), r)
        self.assertEqual(r["routes"], dict(invalid_full=42, valid_full=18,
                                          valid_skip=12, outside_skip=6))
        self.assertEqual(len(r["posthoc"]), 18)
        for row in r["posthoc"]:
            self.assertFalse(row["valid"])
            self.assertEqual(row["guarded"]["start"], row["cut"])
            self.assertFalse(row["guarded"]["fallback"])
            self.assertFalse(row["guarded"]["accepted"])
            self.assertFalse(row["full"]["accepted"])

    def test_injection_must_reach_the_intended_slot(self):
        with patch.object(p.Directory, 'inject', return_value=None):
            with self.assertRaisesRegex(RuntimeError, 'wrong slot'):
                list(p.trial(16, 8, 'evicted'))
        with patch.object(p.Directory, 'inject', lambda db, *args:
                          db.parts[1].execute('DELETE FROM slots WHERE pos=1')):
            with self.assertRaisesRegex(RuntimeError, 'wrong slot'):
                list(p.trial(16, 8, 'last'))

    def test_independent_directory_read(self):
        with ExitStack() as stack:
            b = p.Request(tuple(range(66)))
            ids = p.chain({}, b.blocks())
            db = p.Directory(stack, ids)
            self.assertTrue(p.observed_valid(db, b, ids, b))
            db.parts[0].execute("UPDATE slots SET ident=2 WHERE pos=0")
            self.assertFalse(p.observed_valid(db, b, ids, b))
            self.assertEqual(db.queries, 0)

    def test_exclude_rows_outside_request(self):
        with ExitStack() as stack:
            b = p.Request(tuple(range(66)))
            ids = p.chain({}, b.blocks())
            db = p.Directory(stack, ids + [91, 92])
            rec = p.Receipt(8, ids[7], db.generations())
            for method, count in [('full', 16), ('guarded', 8)]:
                r = p.decision(db, method, rec, 8, ids, [], {})
                self.assertTrue(r['accepted'])
                self.assertEqual(r['rows'], count)
            db.parts[3].execute("DELETE FROM slots WHERE pos=15")
            self.assertFalse(p.decision(db, 'full', None, 8, ids, [], {})['accepted'])

    def test_malformed_interruption(self):
        with ExitStack() as stack:
            db = p.Directory(stack, [1, 2])
            for cut in (0, -1, 2, 3, True, 1.0):
                with self.assertRaises(ValueError):
                    p.decision(db, 'full', None, cut, [1, 2], [], {})
            with self.assertRaises(ValueError):
                p.decision(db, 'full', None, 0, [], [], {})

class StaticShardControls(unittest.TestCase):
    """Post-hoc directory faults, outside the original event matrix."""

    def configurations(self):
        for n in p.LENGTHS:
            for cut in (n // 2, n - 4):
                yield n, cut

    def fixture(self, stack, n, cut):
        request = p.Request(tuple(range(4*n + 2)))
        pool = {}
        ids = p.chain(pool, request.blocks())
        db = p.Directory(stack, ids)
        receipt = p.Receipt(cut, ids[cut-1], db.generations())
        return request, pool, ids, db, receipt

    def test_right_record_wrong_shard(self):
        for n, cut in self.configurations():
            for pos in (0, cut):
                with self.subTest(n=n, cut=cut, pos=pos), ExitStack() as stack:
                    request, pool, ids, db, receipt = self.fixture(stack, n, cut)
                    src, dst = db.parts[pos % 4], db.parts[(pos + 1) % 4]
                    src.execute("DELETE FROM slots WHERE pos=?", (pos,))
                    dst.execute("INSERT INTO slots VALUES(?,?)", (pos, ids[pos]))
                    for part in (src, dst):
                        part.execute("UPDATE generation SET value=value+1")
                        part.commit()
                    self.assertFalse(p.observed_valid(db, request, ids, request))
                    for method in ("full", "guarded"):
                        r = p.decision(db, method, receipt, cut, ids, list(request.blocks()), pool)
                        self.assertEqual(r["rows"], n)
                        self.assertFalse(r["accepted"])
                        self.assertEqual(r["fallback"], method == "guarded")
                        self.assertEqual(r["queries"], 4 if method == "full" else 8)

    def test_generation_count_must_hold_per_shard(self):
        for n, cut in self.configurations():
            with self.subTest(n=n, cut=cut), ExitStack() as stack:
                request, pool, ids, db, receipt = self.fixture(stack, n, cut)
                db.parts[0].execute("DELETE FROM slots WHERE pos=0")
                db.parts[0].execute("DELETE FROM generation")
                db.parts[1].execute("INSERT INTO generation VALUES(1)")
                for part in db.parts:
                    part.commit()
                # A flattened vector still matches, despite the missing shard clock.
                self.assertEqual(tuple(v for v, in db.read("SELECT value FROM generation")),
                                 receipt.generations)
                self.assertFalse(p.observed_valid(db, request, ids, request))
                self.assertFalse(p.decision(db, "full", receipt, cut, ids, [], pool)["accepted"])
                with self.assertRaisesRegex(ValueError, "generation per shard"):
                    p.decision(db, "guarded", receipt, cut, ids, [], pool)

    def test_missing_or_aliased_shard(self):
        for alias in (True, False):
            with ExitStack() as stack:
                _, _, _, db, _ = self.fixture(stack, 16, 8)
                if alias:
                    db.parts[1] = db.parts[0]
                else:
                    db.parts.pop()
                with self.assertRaisesRegex(ValueError, "distinct shards"):
                    db.generations()
                with self.assertRaisesRegex(ValueError, "distinct shards"):
                    db.slots(0, 16)

    def test_invalid_clock_values(self):
        for value in (None, 0, -1, 1.5, "invalid"):
            with self.subTest(value=value), ExitStack() as stack:
                _, _, _, db, _ = self.fixture(stack, 16, 8)
                db.parts[3].execute("UPDATE generation SET value=?", (value,))
                with self.assertRaisesRegex(ValueError, "generation per shard"):
                    db.generations()

    def test_injection_identity_and_generation_owner(self):
        inject = p.Directory.inject

        def wrong_generation(db, event, n, dst):
            db.parts[0].execute("DELETE FROM slots WHERE pos=0")
            db.parts[1].execute("UPDATE generation SET value=value+1")
            for part in db.parts:
                part.commit()

        def no_migration(db, event, n, dst):
            inject(db, "unrelated", n, None)

        for n, cut in self.configurations():
            for event, mutation, message in (
                    ("evicted", wrong_generation, "wrong generation"),
                    ("migrated", no_migration, "wrong connection"),
                    ("unrelated", lambda *args: None, "wrong generation")):
                with self.subTest(n=n, cut=cut, event=event):
                    with patch.object(p.Directory, "inject", mutation):
                        with self.assertRaisesRegex(RuntimeError, message):
                            list(p.trial(n, cut, event))

    def test_unchanged_directory_and_original_failure(self):
        for n, cut in self.configurations():
            for event in ("same", "reused_generation"):
                guarded = next(r for r in p.trial(n, cut, event) if r["method"] == "guarded")
                self.assertTrue(guarded["accepted"])
                self.assertEqual(guarded["start"], cut)
                self.assertEqual(guarded["false_accept"], event == "reused_generation")
