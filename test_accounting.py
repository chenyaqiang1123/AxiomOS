import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from benchmark.accounting import SOURCE, summarize
from runtime import sample


class AccountingTests(unittest.TestCase):
    def test_stat_indices(self):
        fields = ['0'] * 22
        fields[11:15] = ['21', '4', '75', '25']
        fields[21] = '17'
        with patch('runtime.open_stat', return_value=fields):
            data = sample(1)
        ticks = os.sysconf('SC_CLK_TCK')
        self.assertEqual(data['cpu_seconds'], 25 / ticks)
        self.assertEqual(data['waited_children_cpu_seconds'], 100 / ticks)
        self.assertEqual(data['rss_bytes'], 17 * os.sysconf('SC_PAGE_SIZE'))

    def test_live_waited_child(self):
        def waited():
            return sample(os.getpid())['waited_children_cpu_seconds']
        before = waited()
        subprocess.run([sys.executable, '-c', 'import time\n'
                        'end=time.process_time()+0.08\n'
                        'while time.process_time()<end: pass'], check=True, timeout=10)
        self.assertGreater(waited(), before)

    def test_record(self):
        record = json.loads(Path('benchmark/accounting-1.json').read_text())
        self.assertEqual(len(record['blocks']), 24)
        self.assertEqual(summarize(record['blocks']), record['summary'])
        self.assertTrue(all(b['inline']['waited_us'] == 0 for b in record['blocks']))
        self.assertTrue(all(b['build_test']['waited_us'] > 0 for b in record['blocks']))

    def test_accounting_smoke(self):
        out = subprocess.check_output([sys.executable, '-m', 'benchmark.accounting',
                                       '--blocks', '1'], timeout=90)
        report = json.loads(out)
        self.assertEqual(report['inputs'][SOURCE.name], hashlib.sha256(SOURCE.read_bytes()).hexdigest())
        self.assertEqual(len(report['blocks']), 1)
        self.assertEqual(report['summary'], summarize(report['blocks']))
