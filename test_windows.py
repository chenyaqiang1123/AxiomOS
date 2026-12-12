import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch, mock_open

from attribution import reconcile
from benchmark.windows import summary
from runtime import thread_sched_cpu_ns


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.window = json.loads(Path('benchmark/example-window.json').read_text())
        self.events = self.window['slices']

    def test_retries_gaps_and_replay(self):
        self.events.append(self.events[0].copy())
        self.events.reverse()
        result = reconcile(self.window)
        self.assertEqual(result['task_ns'], {'build': 7000000, 'review': 2000000})
        self.assertEqual(result['attempt_ns']['build'], {'first': 3000000, 'retry': 4000000})
        self.assertEqual(result['unknown_ns'], 1000000)

    def test_missing(self):
        self.events.clear()
        self.assertEqual(reconcile(self.window)['unknown_ns'], 10000000)

    def test_overlap(self):
        self.events[1]['start_ns'] -= 1
        with self.assertRaisesRegex(ValueError, 'overlapping'):
            reconcile(self.window)

    def test_conflict(self):
        self.events.append(dict(self.events[0], task='review'))
        with self.assertRaisesRegex(ValueError, 'conflicting'):
            reconcile(self.window)

    def test_invalid(self):
        for change in [dict(worker='another'), dict(task=''), dict(end_ns=True),
                       dict(end_ns=10000001), dict(start_ns=3000000), dict(start_ns=-1)]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                reconcile(dict(self.window, slices=[dict(self.events[0], **change)]))


class CounterTests(unittest.TestCase):
    def test_counter(self):
        for raw, expected in [('20 4 2', 20), ('0 0 0', 0), ('', None),
                              ('-1 2 3', None), ('n/a', None)]:
            with patch('builtins.open', mock_open(read_data=raw)):
                self.assertEqual(thread_sched_cpu_ns(7), expected)
        with patch('builtins.open', side_effect=PermissionError):
            self.assertIsNone(thread_sched_cpu_ns(7))

    def test_recorded_summary(self):
        record = json.loads(Path('benchmark/windows-1.json').read_text())
        self.assertEqual(len(record['blocks']), 24)
        self.assertEqual(summary(record['blocks'], record['ticks_per_second']), record['summary'])
        for block in record['blocks']:
            ledger = reconcile(block['shared'])
            self.assertEqual(ledger['total_ns'], sum(ledger['task_ns'].values()) + ledger['unknown_ns'])

    @unittest.skipIf(thread_sched_cpu_ns(os.getpid()) is None, 'requires schedstat')
    def test_linux_smoke(self):
        data = json.loads(subprocess.check_output(
            [sys.executable, '-m', 'benchmark.windows', '--blocks', '1'], timeout=30))
        self.assertEqual(data['summary']['intervals'], 4)
        self.assertEqual(data['summary']['pre_reap_nonzero_count'], 0)
        self.assertGreater(data['blocks'][0]['child']['after_wait_ticks'], 0)
