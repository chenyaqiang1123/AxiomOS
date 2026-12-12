import unittest, subprocess, sys, json, os
from runtime import sample
class RuntimeTests(unittest.TestCase):
 def test_sample(self): self.assertGreater(sample(os.getpid())['rss_bytes'],0)
 def test_affinity(self):
  r=subprocess.run([sys.executable,'runtime.py','--',sys.executable,'demo_runtime.py'],capture_output=True,text=True)
  self.assertEqual(r.returncode,0,r.stderr); events=list(map(json.loads,r.stdout.splitlines())); self.assertEqual([e['phase'] for e in events],['plan','compile','test','wait','compile','done']); self.assertEqual(len(events[3]['applied']['cpus']),1); self.assertEqual(events[0]['applied'],events[4]['applied']); self.assertGreater(events[2]['telemetry']['cpu_seconds'],0)
 def test_reject(self):
  r=subprocess.run([sys.executable,'runtime.py','--backend','mock','--',sys.executable,'-c',"import os,time; os.write(int(os.environ['AXIOM_EVENT_FD']),b'{\\\"phase\\\":\\\"done\\\"}\\n'); time.sleep(.2)"],capture_output=True,text=True); self.assertEqual(r.returncode,0,r.stderr); self.assertIn({'rejected':True},list(map(json.loads,r.stdout.splitlines())))
