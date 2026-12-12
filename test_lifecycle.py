import unittest, subprocess, sys, json
from lifecycle import Task,Mock
class Tests(unittest.TestCase):
 def test_transition(self):
  out=[]; t=Task(Mock(),out.append); t.event('compile'); t.event('wait'); t.event('done'); self.assertEqual(out[1]['applied']['cpu.weight'],'20'); self.assertEqual(t.seq,3)
 def test_terminal(self):
  t=Task(Mock(),lambda e:None); t.event('plan'); t.event('done'); self.assertRaises(ValueError,t.event,'compile')
 def test_invalid(self):
  t=Task(Mock(),lambda e:None); self.assertRaises(ValueError,t.event,'bad'); self.assertEqual(t.phase,'created')
 def test_failure(self):
  class Broken(Mock):
   def apply(self,p): raise OSError('write failed')
  t=Task(Broken(),lambda e:None); self.assertRaises(OSError,t.event,'plan'); self.assertEqual(t.seq,0)
 def test_live_mock(self):
  r=subprocess.run([sys.executable,'lifecycle.py','--mock','--interval','.05','--','sleep','.5'],capture_output=True,text=True); self.assertEqual(r.returncode,0,r.stderr); self.assertEqual([json.loads(x)['phase'] for x in r.stdout.splitlines()],['plan','compile','test','wait','done'])
