import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from benchmark.key_audit import candidate, normalized, probes, schedule
from benchmark.key_results import ENDS, ROOT, load, report


class KeyAuditTests(unittest.TestCase):
    def test_position_only(self):
        first = b'# 1 "a.h" 1\n\nint x;\n'
        other = b'# 12 "a.h" 1\n \t\nint x;\n'
        self.assertEqual(normalized(first), normalized(other))
        for change in (first.replace(b'a.h', b'b.h'), first.replace(b' 1\n', b' 2\n'),
                       first.replace(b'int x', b'int y'), first+b'#pragma pack(1)\n'):
            self.assertNotEqual(normalized(first), normalized(change))

    def test_guard(self):
        for text in (b'__builtin_LINE()', b'__builtin_FILE()', b'__builtin_COLUMN()',
                     b'__builtin_source_location()'):
            self.assertEqual(candidate('u', 'cc', 'old', text), 'old')
        self.assertEqual(candidate('u', 'cc', 'old', b'x', ('-g',)), 'old')
        self.assertNotEqual(candidate('u', 'cc', 'old', b'x'), candidate('v', 'cc', 'old', b'x'))

    def test_gcc_probe(self):
        if not shutil.which('cc') or b'clang' in subprocess.check_output(['cc', '--version']).lower():
            self.skipTest('GCC fixture')
        with tempfile.TemporaryDirectory() as tmp:
            pair = probes(Path(tmp), 'cc')[1]
            self.assertEqual(pair[0][1], pair[1][1])
            self.assertNotEqual(pair[0][2], pair[1][2])
            self.assertNotEqual(pair[0][3], pair[1][3])

    def test_pairs(self):
        rows = list(schedule())
        self.assertEqual(len(rows), 8)
        self.assertEqual([a for _,a in rows[::2]].count('strict'), 2)
        for i in range(4):
            self.assertEqual({a for b,a in rows if b == i}, {'strict','candidate'})

    def test_archives(self):
        for window in ENDS:
            histories = []
            for arch in ('x86_64', 'aarch64'):
                data = load(window, arch)
                histories.append([r[0] for r in data['revs']])
                self.assertEqual(data['meta']['sha'], '3a9d75c711ca888cd0f068b109a41dae95d165c7')
                self.assertEqual(data['meta']['run'], '50720347858')
                expected = ROOT/f'key-results-{window}-{arch}.json'
                self.assertEqual(report(data), json.loads(expected.read_text()))
            self.assertEqual(*histories)

    def test_tampering(self):
        data = load('recent', 'aarch64')
        data['rows'][0][4][0][1] += 1
        with self.assertRaisesRegex(ValueError, 'occupancy'):
            report(data)
        data['rows'][0][4][0][1] -= 1
        data['rows'][0][4][0][0] = 0
        with self.assertRaisesRegex(ValueError, 'hit'):
            report(data)
        data['rows'].pop()
        with self.assertRaisesRegex(ValueError, 'missing build'):
            report(data)
        data['objects'][1][2] = data['objects'][0][2]
        data['objects'][1][3] = data['objects'][0][3]+1
        with self.assertRaisesRegex(ValueError, 'conflicting outputs'):
            report(data)


class MemoTests(unittest.TestCase):
    def test_one_mapping_per_unit(self):
        from benchmark.key_audit import LastKey
        memo = LastKey()
        for unit, key in [('a', 'k'), ('b', 'h'), ('a', 'k'), ('a', 'q'), ('a', 'k')]:
            raw = key.encode()
            self.assertEqual(memo.select(unit, 'cc', key, raw), candidate(unit, 'cc', key, raw))
        self.assertEqual(memo.computations, 4)
        self.assertEqual(len(memo.pairs), 2)

    def test_three_way_balance(self):
        from benchmark.key_audit import memo_schedule
        order = list(memo_schedule())
        self.assertEqual(len(order), 9)
        for i in range(3):
            self.assertEqual({a for _,a in order[i::3]}, {'strict','candidate','memo'})

    def test_followup(self):
        for window in ENDS:
            for arch in ('x86_64', 'aarch64'):
                data = load(window, arch, True)
                self.assertEqual(data['meta']['sha'], '0337d13711aba224843be51d3937738663691d53')
                self.assertEqual(data['meta']['run'], '50720766481')
                self.assertEqual([r[0] for r in data['revs']],
                                 [r[0] for r in load(window, arch)['revs']])
                expected = ROOT/f'memo-results-{window}-{arch}.json'
                self.assertEqual(report(data, True), json.loads(expected.read_text()))
                next(r for r in data['rows'] if r[1] == 'memo')[5] += 1
                with self.assertRaisesRegex(ValueError, 'computation count'):
                    report(data, True)


class AccountingTests(unittest.TestCase):
    def test_elapsed_and_hit_totals(self):
        from benchmark.key_tradeoff import decompose
        for window in ENDS:
            for arch in ('x86_64', 'aarch64'):
                for follow in (False, True):
                    data = load(window, arch, follow)
                    totals = decompose(data, follow)
                    means = report(data, follow)['means']
                    left = 'memo' if follow else 'candidate'
                    self.assertAlmostEqual(totals['total_ms'],
                                           means[left]['ms']-means['strict']['ms'], places=3)
                    self.assertAlmostEqual(totals['total_ms'], sum(totals[k+'_ms'] for k in
                                           ('gained', 'lost', 'both_miss', 'other')), places=3)
                    counts = totals['events']
                    self.assertEqual(counts.get('gained_hits', 0)-counts.get('lost_hits', 0),
                                     means[left]['hits']-means['strict']['hits'])
