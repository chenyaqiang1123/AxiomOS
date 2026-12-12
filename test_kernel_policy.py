import unittest, struct
from kernel.phase_map import encode
class KernelPolicyTest(unittest.TestCase):
    def test_encoding(self):
        for i,p in enumerate(('plan','compile','test','wait')):
            self.assertEqual(encode(42,p),(struct.pack('=I',42),struct.pack('=I',i)))
    def test_invalid(self):
        for pid in (0,-1,2**32,True):
            with self.assertRaises(ValueError): encode(pid,'plan')
        with self.assertRaises(ValueError): encode(42,'done')
