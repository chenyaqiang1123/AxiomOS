import unittest, subprocess, sys, json, os
from unittest.mock import patch
from runtime import sample, Affinity
class RuntimeTests(unittest.TestCase):
 def test_sample(self): self.assertGreater(sample(os.getpid())['rss_bytes'],0)
 def test_affinity(self):
  before = sorted(os.sched_getaffinity(0))
  r=subprocess.run([sys.executable,'runtime.py','--',sys.executable,'demo_runtime.py'],capture_output=True,text=True)
  self.assertEqual(r.returncode,0,r.stderr); events=list(map(json.loads,r.stdout.splitlines())); self.assertEqual([e['phase'] for e in events],['plan','compile','test','wait','compile','done']); self.assertEqual(len(events[3]['applied']['cpus']),1); self.assertEqual(events[0]['applied'],events[4]['applied']); self.assertGreater(events[2]['telemetry']['cpu_seconds'],0)
  self.assertEqual(sorted(os.sched_getaffinity(0)), before)
 def test_default_affinity_warns(self):
  command = ['--', sys.executable, '-c', 'pass']
  r = subprocess.run([sys.executable, 'runtime.py', *command], capture_output=True, text=True)
  self.assertEqual(r.returncode, 0, r.stderr)
  self.assertEqual(r.stderr.count("legacy 'affinity' backend"), 1)
  for backend in ('observe', 'affinity', 'mock'):
   with self.subTest(backend=backend):
    r = subprocess.run([sys.executable, 'runtime.py', '--backend', backend, *command], capture_output=True, text=True)
    self.assertEqual(r.returncode, 0, r.stderr)
    self.assertNotIn("legacy 'affinity' backend", r.stderr)
 def test_affinity_close_does_not_restore_reaped_pid(self):
  backend = Affinity.__new__(Affinity)
  backend.pid = 12345
  backend.allowed = [0, 1]
  with patch.object(os, 'sched_setaffinity', create=True) as setaffinity:
   backend.close()
   setaffinity.assert_not_called()
 def test_reject(self):
  r=subprocess.run([sys.executable,'runtime.py','--backend','mock','--',sys.executable,'-c',"import os,time; os.write(int(os.environ['AXIOM_EVENT_FD']),b'{\\\"phase\\\":\\\"done\\\"}\\n'); time.sleep(.2)"],capture_output=True,text=True); self.assertEqual(r.returncode,0,r.stderr); self.assertIn({'rejected':True},list(map(json.loads,r.stdout.splitlines())))
