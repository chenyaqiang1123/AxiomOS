import copy
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from benchmark.delivery import summarize
from deploy import delivery as d

SPEC = d.read(d.DEFAULT)


class ContractTests(unittest.TestCase):
    def test_invalid_requests(self):
        for change in (dict(version=True), dict(task='other'), dict(requires=['native-elf']),
                       dict(max_executable_bytes=False), dict(max_executable_bytes=-1),
                       dict(linkage='unknown'), dict(command='unsupported')):
            with self.subTest(change=change), self.assertRaises(d.Rejected):
                d.validate(dict(SPEC, **change))

    def test_incompatible_policy(self):
        with patch.object(d, 'invoke') as call, self.assertRaisesRegex(d.Rejected, 'conflicts'):
            d.resolve(dict(SPEC, linkage='static'), allow='dynamic')
        call.assert_not_called()

    def test_aliases_and_exclusion(self):
        with patch.object(d, 'TOOLS', (Path(sys.executable), Path(sys.executable))):
            self.assertEqual(len(list(d.candidates(SPEC))), 2)
        with patch.object(d, 'TOOLS', ()), self.assertRaises(d.Rejected):
            d.resolve(SPEC)

    def test_data(self):
        raw = d.read(d.ROOT / 'benchmark/delivery-1.json')
        ids = set()
        for mode, report in raw['results'].items():
            self.assertEqual(len(report['blocks']), 16)
            lock = report['lock']
            self.assertEqual(lock['provider']['linkage'], mode)
            self.assertEqual(lock['contract_sha256'], d.digest(d.canonical(raw['contract'])))
            ids.add(lock['artifact']['sha256'])
            self.assertEqual(report['summary'], summarize(report['blocks']))
            for row in report['blocks']:
                self.assertEqual(set(row), {'direct', 'resolve', 'replay'})
                for item in row.values():
                    self.assertEqual(item['sha256'], lock['artifact']['sha256'])
        self.assertEqual(len(ids), 2)


@unittest.skipUnless(os.geteuid() != 0 and d.READELF.is_file() and any(d.candidates(SPEC)),
                     'requires unprivileged local C compiler and readelf')
class DeliveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lock = d.resolve(SPEC, allow='dynamic')['lock']

    def test_cli_replay(self):
        with tempfile.TemporaryDirectory() as directory:
            lock = Path(directory) / 'plan.json'
            cmd = [sys.executable, '-m', 'deploy.delivery']
            result = subprocess.check_output([*cmd, '--record', lock], timeout=60)
            self.assertIn(d.EXPECTED.strip(), result)
            self.assertEqual(result, subprocess.check_output([*cmd, '--replay', lock], timeout=60))
            self.assertEqual(subprocess.run([*cmd, '--record', lock], capture_output=True).returncode, 78)

    def test_input_or_provider_drift(self):
        for field, name in [('provider', 'compiler_sha256'), ('sources', 'policy.h')]:
            locked = copy.deepcopy(self.lock)
            locked[field][name] = '0' * 64
            with patch.object(d, 'invoke') as call, self.assertRaises(d.Rejected):
                d.resolve(SPEC, locked)
            call.assert_not_called()
        with self.assertRaises(d.Rejected):
            d.resolve(SPEC, self.lock, allow='static')
        with self.assertRaises(d.Rejected):
            d.resolve(dict(SPEC, max_executable_bytes=2097151), self.lock)

    def test_size_and_hash_checked_before_task(self):
        locked = copy.deepcopy(self.lock)
        locked['artifact']['sha256'] = '0' * 64
        for spec, pin, cause in [(dict(SPEC, max_executable_bytes=1), None, 'exceeds'),
                                 (SPEC, locked, 'artifact drift')]:
            with patch.object(d, 'invoke', wraps=d.invoke) as calls, self.assertRaisesRegex(d.Rejected, cause):
                d.resolve(spec, pin, allow='dynamic')
            self.assertFalse(any(c.args[0][0] == './test_policy' for c in calls.call_args_list))

    def test_incompatible_driver_fallback(self):
        if not Path('/usr/bin/c99').exists():
            self.skipTest('C99 driver unavailable')
        with patch.object(d, 'TOOLS', (Path('/usr/bin/c99'), *d.TOOLS)):
            result = d.resolve(SPEC, allow='dynamic')
            if result['lock']['provider']['compiler'] == '/usr/bin/c99':
                self.skipTest('this C99 driver accepts C11')
            self.assertIn('c99/dynamic/probe', result['skipped'][0])

    def test_failed_workload_is_not_retried(self):
        invoke = d.invoke
        attempts = []

        def altered_output(argv, cwd):
            data = invoke(argv, cwd)
            if argv[0] == './test_policy':
                attempts.append(1)
                return b'unexpected'
            return data

        with patch.object(d, 'invoke', side_effect=altered_output), self.assertRaises(RuntimeError):
            d.resolve(SPEC)
        self.assertEqual(attempts, [1])
