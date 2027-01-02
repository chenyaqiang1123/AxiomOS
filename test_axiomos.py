import unittest, subprocess, sys, json
from unittest.mock import Mock, patch
import axiomos
from axiomos import PHASES,POLICIES
class Tests(unittest.TestCase):
 def test_no_preexec_fn_and_uses_nice_wrapper(self):
  with patch('axiomos.subprocess.run', return_value=Mock(returncode=0)) as run:
   self.assertEqual(axiomos.run('compile', ['true']), 0)
  self.assertEqual(run.call_args.args[0], ['nice', '-n', '5', '--', 'true'])
  self.assertNotIn('preexec_fn', run.call_args.kwargs)
 def test_mapping(self):
  self.assertTrue(all(x in POLICIES for x in PHASES.values()))
 def test_dry(self):
  x=subprocess.check_output([sys.executable,'axiomos.py','--phase','compile','--dry-run']); self.assertEqual(json.loads(x)['nice'],5)
 def test_real(self):
  x=subprocess.check_output([sys.executable,'axiomos.py','--phase','wait','--',sys.executable,'-c','import os; assert os.nice(0)>=10']); self.assertEqual(json.loads(x)['exit_code'],0)
 def test_failure(self):
  x=subprocess.run([sys.executable,'axiomos.py','--phase','test','--','false'],capture_output=True); self.assertEqual(x.returncode,1)
if __name__=='__main__': unittest.main()
