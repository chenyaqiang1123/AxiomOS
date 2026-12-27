"""Check exact decisions, denominators, archive identity and abort behavior."""
from itertools import product
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from benchmark import check_use as m, check_use_capture as recorder


class CheckUse(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.path = Path(m.__file__).with_name('check-use-results.jsonl')
        cls.rows = [json.loads(line) for line in cls.path.read_bytes().splitlines()]
        cls.index = {(r['method'], r['event'], r['cut']): r for r in cls.rows}

    def test_matrix_and_archive_determinism(self):
        # This checks deterministic reproduction and archive identity, not an
        # independent oracle for the experiment's semantics.
        self.assertEqual(len(self.rows), 160)
        self.assertEqual(set(self.index), set(product(m.METHODS, m.EVENTS, m.CUTS)))
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)/'results'
            recorder.capture(out)
            self.assertEqual(out.read_bytes(), self.path.read_bytes())
            with self.assertRaises(FileExistsError):
                recorder.capture(out)

    def test_abort_does_not_publish_short_or_large_results(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)/'results'
            for fake in ([{}], [{'field': 'a'*1048576}], [{}]*161):
                with patch.object(recorder, 'run', return_value=fake):
                    with self.assertRaises(RuntimeError):
                        recorder.capture(out)
                self.assertFalse(out.exists())

    def test_reference_from_schedule(self):
        # Independently encode the committed state expected from the schedule.
        base = ('A', 1, 7, 1, 0)
        final = dict(none=base, other=base, move=('A', 1, 7, 1, 1), delete=None,
                     rebind=('B', 2, 8, 1, 0), recreate=('A', 2, 8, 1, 0),
                     revoke=('A', 1, 7, 0, 0), reuse=('B', 2, 7, 1, 0))
        for (method, event, cut), r in self.index.items():
            pinned = (method == 'pin' and cut in ('after_v', 'after_r')
                      and event in ('delete', 'rebind', 'recreate', 'move', 'reuse'))
            expected = base if pinned or cut == 'after_u' else final[event]
            self.assertEqual(None if r['observed'] is None else tuple(r['observed']), expected)
            valid = pinned or cut == 'after_u' or event in ('none', 'other', 'move')
            self.assertEqual(r['deferred'], pinned)
            self.assertEqual(r['valid'], valid)
            self.assertEqual(r['wrong'], not valid and r['delivered'] is not None)
            if valid:
                self.assertEqual(r['delivered'], 'A')
                self.assertFalse(r['rejected_valid'])

    def test_in_scope_counts(self):
        for method, expected in [('once', (16, 6, 3, 2, 0)), ('recheck', (16, 3, 3, 1, 0)),
                                 ('snapshot', (16, 8, 3, 2, 0)), ('pin', (22, 2, 1, 2, 8)),
                                 ('conditional', (16, 0, 3, 0, 0))]:
            selected = [r for r in self.rows if r['method'] == method and r['event'] != 'reuse']
            self.assertEqual(len(selected), 28)
            fields = ('valid', 'wrong', 'missing', 'revoked_delivery', 'deferred')
            self.assertEqual(tuple(sum(r[f] for r in selected) for f in fields), expected)

    def test_recheck_window(self):
        earlier = self.index['recheck', 'rebind', 'after_v']
        later = self.index['recheck', 'rebind', 'after_r']
        self.assertFalse(earlier['read_attempted'])
        self.assertEqual(later['delivered'], 'B')
        self.assertTrue(later['wrong'])

    def test_snapshot_stays_readable_after_delete(self):
        r = self.index['snapshot', 'delete', 'after_v']
        self.assertIsNone(r['observed'])
        self.assertEqual(r['delivered'], 'A')
        self.assertTrue(r['wrong'])

    def test_equal_bytes_new_incarnation(self):
        r = self.index['once', 'recreate', 'after_r']
        self.assertEqual(r['observed'][:3], ['A', 2, 8])
        self.assertEqual(r['delivered'], 'A')
        self.assertTrue(r['wrong'])

    def test_pin_cannot_stop_revocation(self):
        r = self.index['pin', 'revoke', 'after_v']
        self.assertFalse(r['deferred'])
        self.assertTrue(r['revoked_delivery'])

    def test_generation_reuse_outside_contract(self):
        for method in m.METHODS:
            cases = [self.index[method, 'reuse', cut] for cut in m.CUTS]
            self.assertEqual(sum(r['wrong'] for r in cases), 1 if method == 'pin' else 3)
            self.assertTrue(cases[0]['wrong'])
            self.assertFalse(cases[-1]['wrong'])
