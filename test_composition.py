import itertools
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from axiom_core import Observe, supervise
from benchmark.composition import summarize
from deploy.build import MODULES, ROOT, build
from deploy.observe import MissingCounter, compose


class CompositionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name)

    def test_all_selections_and_availability(self):
        for i, modes in enumerate(itertools.product(['off', 'required', 'optional'], repeat=2)):
            profile = {'version': 1, 'required': [], 'optional': []}
            for name, mode in zip(MODULES, modes):
                if mode != 'off':
                    profile[mode].append(name)
            source = self.temp / 'manifest.json'
            source.write_text(json.dumps(profile))
            target = self.temp / f'{i}.pyz'
            build(target, source)
            selected = set(profile['required'] + profile['optional'])
            with ZipFile(target) as archive:
                expected = {'axiom_core.py', 'selection.py', '__main__.py', 'LICENSE'}
                self.assertEqual(set(archive.namelist()), expected | {MODULES[c] for c in selected})
            actual = json.loads(subprocess.check_output(
                [sys.executable, '-I', str(target), '--describe'], cwd=self.temp, timeout=5))
            for key in ('required', 'optional'):
                self.assertEqual(actual[key], sorted(profile[key]))
            for proc, leader in itertools.product([True, False], repeat=2):
                with self.subTest(modes=modes, proc=proc, leader=leader), \
                     patch('axiom_proc.process_sample', return_value={'cpu_seconds': 0} if proc else None) as p, \
                     patch('axiom_sched.thread_sched_cpu_ns', return_value=0 if leader else None) as s:
                    absent = selected - {c for c, ok in zip(MODULES, [proc, leader]) if ok}
                    collect = compose(actual)
                    if absent.intersection(profile['required']):
                        with self.assertRaises(MissingCounter):
                            collect(1, True)
                    else:
                        data = collect(1, True) or {}
                        self.assertEqual(set(data.get('unavailable', [])), absent)
                    self.assertEqual(p.called, 'process' in selected)
                    self.assertEqual(s.called, 'leader' in selected)

    def test_invalid_manifests(self):
        target = self.temp / 'invalid.pyz'
        spec = dict(version=1, required=[], optional=[])
        for kwargs in [dict(version=True), dict(version=2), dict(extra=1), dict(required='process'),
                       dict(optional=['gpu']), dict(required=['leader'], optional=['leader'])]:
            path = self.temp / 'invalid.json'
            path.write_text(json.dumps(dict(spec, **kwargs)))
            with self.assertRaises(ValueError):
                build(target, path)
            self.assertFalse(target.exists())
        path.write_text('{"version":1,"version":1,"required":[],"optional":[]}')
        with self.assertRaises(ValueError):
            build(target, path)

    def test_unavailable_before_exec(self):
        marker = self.temp / 'ran'
        cmd = [sys.executable, '-c', 'import sys; open(sys.argv[1],"w").close()', str(marker)]
        with patch('axiom_sched.thread_sched_cpu_ns', return_value=None):
            for key in ['required', 'optional']:
                spec = dict(required=[], optional=[])
                spec[key].append('leader')
                records = []
                if key == 'required':
                    with self.assertRaises(MissingCounter):
                        supervise(cmd, Observe(), records.append, compose(spec))
                    self.assertFalse(marker.exists())
                else:
                    self.assertEqual(supervise(cmd, Observe(), records.append, compose(spec)), 0)
                    self.assertTrue(marker.exists())
                    self.assertEqual(records[0]['telemetry']['unavailable'], ['leader'])

    def test_late_loss(self):
        with patch('axiom_sched.thread_sched_cpu_ns', side_effect=[0, None]):
            collect = compose(dict(required=['leader'], optional=[]))
            self.assertEqual(collect(1, True)['leader_sched_cpu_ns'], 0)
            self.assertEqual(collect(1, False)['unavailable'], ['leader'])

    def test_measurement_record(self):
        report = json.loads((ROOT / 'benchmark/composition-1.json').read_text())
        self.assertEqual(len(report['blocks_ns']), 12)
        self.assertEqual(summarize(report['blocks_ns']), report['median_ms'])
        self.assertEqual(len({a['core_sha256'] for a in report['artifacts'].values()}), 1)

    @unittest.skipIf(os.geteuid() == 0, 'use unprivileged account')
    def test_event_only_failure(self):
        target = self.temp / 'events.pyz'
        build(target, ROOT / 'deploy/profiles/events.json')
        run = subprocess.run([sys.executable, '-I', str(target), '--', sys.executable,
                              '-c', 'raise SystemExit(7)'], capture_output=True,
                             text=True, timeout=5, cwd=self.temp)
        self.assertEqual(run.returncode, 7)
        events = [json.loads(line) for line in run.stdout.splitlines()]
        self.assertEqual([e['phase'] for e in events], ['plan', 'failed'])
        self.assertTrue(all(e['telemetry'] is None for e in events))
