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
