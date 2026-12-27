"""Independent oracle for consume-revalidation evidence."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from benchmark import consume_revalidation as experiment
from benchmark import consume_revalidation_capture as capture

P=("blind_consume","auth_u_blind_consume","revalidate_u2","revalidate_u2_auth_read","revalidate_u2_barrier")
S=tuple([f"S{i:02d}" for i in range(1,7)]+[f"X{i:02d}" for i in range(1,7)])
M=("authoritative_valid_at_U","delivered_at_U","wrong_delivery_at_U","authoritative_valid_at_U2","revalidation_attempts","revalidation_blocked","consumed_stale","effect_after_revocation","identity_mismatch_effect","expired_effect","rejected_consume","false_reject","wait_steps","blocked_steps","barrier_timeout","rejected_by_barrier")

def values(**kw):
    d={k:0 for k in M}; d["delivered_at_U"]=None; d.update(kw); return tuple(d[k] for k in M)

class ConsumeRevalidationTest(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
    cls.archive=Path(experiment.__file__).with_name("consume-revalidation-results.jsonl")
    cls.rows=[json.loads(x) for x in cls.archive.read_bytes().splitlines()]
    cls.index={(r["scenario"],r["path"]):r for r in cls.rows}

 def test_matrix_bytes_and_capture_abort(self):
    self.assertEqual(list(self.index),[(s,p) for s in S for p in P]); self.assertEqual(len(self.rows),60)
    self.assertEqual(len({r["case_id"] for r in self.rows}),60)
    with tempfile.TemporaryDirectory() as td:
      out=Path(td)/"rows"; capture.capture(out); self.assertEqual(out.read_bytes(),self.archive.read_bytes())
      with self.assertRaises(FileExistsError): capture.capture(out)
    for fake in ([{}],[{}]*61,[{"x":"z"*1048576}]*60):
      with tempfile.TemporaryDirectory() as td, patch.object(capture,"run",return_value=fake):
       out=Path(td)/"rows"
       with self.assertRaises(RuntimeError): capture.capture(out)
       self.assertFalse(out.exists())

 def test_independent_full_numeric_oracle(self):
    R={}
    def put(s,paths,**v):
      for p in paths: R[s,p]=values(**v)
    blind=P[:2]; rev=P[2:]
    put("S01",blind,authoritative_valid_at_U=1,delivered_at_U="A",authoritative_valid_at_U2=1)
    put("S01",rev,authoritative_valid_at_U=1,delivered_at_U="A",authoritative_valid_at_U2=1,revalidation_attempts=1)
    put("S02",P)
    put("S03",P[:1],delivered_at_U="A",wrong_delivery_at_U=1,consumed_stale=1,effect_after_revocation=1)
    put("S03",P[1:2]); put("S03",rev,delivered_at_U="A",wrong_delivery_at_U=1,revalidation_attempts=1,revalidation_blocked=1,rejected_consume=1)
    put("S04",blind,authoritative_valid_at_U=1,delivered_at_U="A",consumed_stale=1,effect_after_revocation=1)
    put("S04",rev,authoritative_valid_at_U=1,delivered_at_U="A",revalidation_attempts=1,revalidation_blocked=1,rejected_consume=1)
    put("S05",blind,authoritative_valid_at_U=1,delivered_at_U="A",consumed_stale=1,effect_after_revocation=1)
    put("S05",P[2:3],authoritative_valid_at_U=1,delivered_at_U="A",revalidation_attempts=1,consumed_stale=1,effect_after_revocation=1)
    put("S05",P[3:4],authoritative_valid_at_U=1,delivered_at_U="A",revalidation_attempts=1,revalidation_blocked=1,rejected_consume=1)
    put("S05",P[4:],authoritative_valid_at_U=1,delivered_at_U="A",revalidation_attempts=1,revalidation_blocked=1,rejected_consume=1,wait_steps=1,blocked_steps=1)
    put("S06",blind,authoritative_valid_at_U=1,delivered_at_U="A",consumed_stale=1,expired_effect=1)
    put("S06",rev,authoritative_valid_at_U=1,delivered_at_U="A",revalidation_attempts=1,revalidation_blocked=1,rejected_consume=1)
    put("X01",blind,authoritative_valid_at_U=1,delivered_at_U="A",authoritative_valid_at_U2=1,consumed_stale=1,effect_after_revocation=1)
    put("X01",rev,authoritative_valid_at_U=1,delivered_at_U="A",authoritative_valid_at_U2=1,revalidation_attempts=1,consumed_stale=1,effect_after_revocation=1)
    put("X02",blind,authoritative_valid_at_U=1,delivered_at_U="A",authoritative_valid_at_U2=1)
    put("X02",rev,authoritative_valid_at_U=1,delivered_at_U="A",authoritative_valid_at_U2=1,revalidation_attempts=1)
    put("X03",blind,authoritative_valid_at_U=1,delivered_at_U="A",consumed_stale=1,identity_mismatch_effect=1)
    put("X03",rev,authoritative_valid_at_U=1,delivered_at_U="A",revalidation_attempts=1,revalidation_blocked=1,rejected_consume=1)
    put("X04",blind,authoritative_valid_at_U=1,delivered_at_U="A",authoritative_valid_at_U2=1)
    put("X04",rev,authoritative_valid_at_U=1,delivered_at_U="A",authoritative_valid_at_U2=1,revalidation_attempts=1,rejected_consume=1,false_reject=1)
    put("X05",blind,authoritative_valid_at_U=1,delivered_at_U="A",authoritative_valid_at_U2=1)
    put("X05",P[2:4],authoritative_valid_at_U=1,delivered_at_U="A",authoritative_valid_at_U2=1,revalidation_attempts=1)
    put("X05",P[4:],authoritative_valid_at_U=1,delivered_at_U="A",authoritative_valid_at_U2=1,revalidation_attempts=1,rejected_consume=1,false_reject=1,wait_steps=2,blocked_steps=3,barrier_timeout=1,rejected_by_barrier=1)
    put("X06",blind,authoritative_valid_at_U=1,delivered_at_U="A",consumed_stale=1,effect_after_revocation=1)
    put("X06",(P[2],P[4]),authoritative_valid_at_U=1,delivered_at_U="A",revalidation_attempts=1,consumed_stale=1,effect_after_revocation=1)
    put("X06",P[3:4],authoritative_valid_at_U=1,delivered_at_U="A",revalidation_attempts=1,revalidation_blocked=1,rejected_consume=1)
    self.assertEqual(len(R),60)
    for key,row in self.index.items(): self.assertEqual(tuple(row[k] for k in M),R[key],(key,M))

 def test_schema_timing_and_accounting(self):
    fields=set("case_id path scenario category layer event t_e_step delta wait_cap_k writer_cooperation u2_available t_u t_u2_actual t_effect observed_identity_u observed_identity_u2 authoritative_valid_at_U authoritative_valid_at_U2 authoritative_valid_at_effect delivered_at_U payload_match wrong_delivery_at_U effect_executed consumed_stale effect_after_revocation identity_mismatch_effect expired_effect revalidation_attempts revalidation_blocked rejected_consume false_reject wait_steps blocked_steps barrier_timeout rejected_by_barrier post_u_revocation post_u2_revocation queue_bypass revocation_never_visible revocation_lag_steps other_queue_converged".split())
    for r in self.rows:
      self.assertEqual(set(r),fields); self.assertEqual(r["t_u2_actual"],3+r["wait_steps"]); self.assertEqual(r["t_effect"],r["t_u2_actual"]+1)
      self.assertEqual(r["effect_executed"],int(r["delivered_at_U"] is not None and not r["rejected_consume"]))

if __name__=="__main__": unittest.main()
