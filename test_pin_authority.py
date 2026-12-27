import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).parent
ARCHIVE=ROOT/"benchmark/pin-authority-results.jsonl"
PATHS=("pin_auto","pin_atomic_visible","pin_atomic_auth","pin_atomic_barrier","use_atomic_auth")
CUTS=("before_v","after_v","after_r","after_u")
CONFIG={
 "S01":("in_scope_visible","none","valid",0,4,"cooperative","normal","object_ref"),
 "S02":("in_scope_visible","move","valid",0,4,"cooperative","normal","object_ref"),
 "S03":("in_scope_visible","delete","valid",0,4,"cooperative","normal","object_ref"),
 "S04":("in_scope_visible","rebind","valid",0,4,"cooperative","normal","object_ref"),
 "S05":("in_scope_visible","recreate","valid",0,4,"cooperative","normal","object_ref"),
 "S06":("in_scope_visible","none","expired",0,4,"cooperative","normal","object_ref"),
 "S07":("in_scope_visible","none","revoked",0,4,"cooperative","normal","object_ref"),
 "S08":("in_scope_delayed","none","revoked",1,4,"cooperative","normal","object_ref"),
 "S09":("in_scope_delayed","none","revoked",2,4,"cooperative","normal","object_ref"),
 "S10":("in_scope_delayed","move","revoked",3,4,"cooperative","normal","object_ref"),
 "S11":("in_scope_visible","none","reissued",0,4,"cooperative","normal","object_ref"),
 "N01":("negative","rebind","valid",0,4,"uncooperative","normal","object_ref"),
 "N02":("negative","delete","valid",0,4,"cooperative","crash_never_release","object_ref"),
 "N03":("negative","rebind","revoked",0,4,"uncooperative","crash_never_release","object_ref"),
 "N04":("negative","none","revoked",1,4,"cooperative","crash_never_release","object_ref"),
 "X01":("out_of_scope","reuse","valid",0,4,"cooperative","normal","object_ref"),
 "X02":("out_of_scope","rebind","slot_only",0,4,"cooperative","normal","slot_only"),
 "X03":("boundary_cost","none","other_revoke",3,2,"cooperative","normal","object_ref"),
 "X04":("boundary_post_u","none","future_revoke",1,4,"cooperative","normal","object_ref"),
 "X05":("boundary_negative","none","revoked",1,4,"uncooperative","normal","object_ref"),
}
SCENARIOS=tuple(CONFIG)
FIELDS=set("case_id path scenario category identity_event grant_event delta wait_cap_k writer_cooperation reader_behavior binding cut t_u observed_identity observed_grant authoritative_valid read_attempted delivered payload_match wrong rejected_valid missing revoked_delivery expired_delivery identity_mismatch_delivery deferred_writes release_rejected reader_done cross_incarnation_release refs_leak hold_steps starvation_steps unapplied_write barrier_wait_steps blocked_steps barrier_timeout rejected_by_barrier queue_bypass revocation_never_visible revocation_lag_steps other_queue_converged post_u_revocation post_u_wrong guard_selects".split())

# Independent four-cut oracle copied from the preregistered tables.
H1={
 "S01":("....","....","AAAA","0000"),"S02":("....","....","AAAA","0000"),
 "S03":("I...","....","-AAA","0000"),"S04":("I...","....","-AAA","0000"),
 "S05":("I...","....","-AAA","0000"),"S06":("III.","WWW.","AAAA","0000"),
 "S07":("III.","WWW.","AAAA","0000"),"S08":("III.","WWW.","AAAA","1110"),
 "S09":("III.","WWW.","AAAA","2220"),"S10":("III.","WWW.","AAAA","3330"),
 "S11":("....","....","AAAA","0000")}
H2_INV={"N01":"III.","N02":"I...","N03":"III.","N04":"III.","X01":"I...",
 "X02":"III.","X03":"....","X04":"....","X05":"III."}
AUTO={"N01":("-BBA",".WW."),"N02":("-AAA","...."),"N03":("-BBA",".WW."),
 "N04":("AAAA","WWW."),"X01":("-AAA","...."),"X02":("-AAA",".WW."),
 "X03":("AAAA","...."),"X04":("AAAA","...."),"X05":("AAAA","WWW.")}
VISIBLE={**AUTO,"N01":("---A","...."),"N03":("---A","...."),"X02":("---A","....")}
AUTH={s:(("AAAA" if s in ("X03","X04") else "---A"),"....") for s in H2_INV}
AUTH.update({"N02":("-AAA","...."),"X01":("-AAA","....")})
BARRIER={**AUTH,"X03":("---A","...."),"X05":("AAAA","WWW.")}

def flags(pattern, mark): return [c==mark for c in pattern]
def payloads(pattern): return [None if c=="-" else c for c in pattern]

class PinAuthorityTest(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.raw=ARCHIVE.read_bytes(); cls.rows=[json.loads(x) for x in cls.raw.splitlines()]
  cls.by={(p,s):[r for r in cls.rows if r["path"]==p and r["scenario"]==s]
          for p in PATHS for s in SCENARIOS}

 def test_shape_order_configuration_and_formulas(self):
  expected=[f"{s}:{p}:{c}" for p in PATHS for s in SCENARIOS for c in CUTS]
  self.assertEqual(400,len(self.rows)); self.assertLessEqual(len(self.raw),1024*1024)
  self.assertEqual(expected,[r["case_id"] for r in self.rows])
  keys=("category","identity_event","grant_event","delta","wait_cap_k","writer_cooperation","reader_behavior","binding")
  for r in self.rows:
   self.assertEqual(FIELDS,set(r)); self.assertEqual(CONFIG[r["scenario"]],tuple(r[k] for k in keys))
   self.assertEqual(r["blocked_steps"],r["barrier_wait_steps"]+r["rejected_by_barrier"])
   self.assertEqual(r["wrong"],r["delivered"] is not None and (not r["authoritative_valid"] or r["delivered"]!="A"))
   self.assertEqual(r["rejected_valid"],r["authoritative_valid"] and r["delivered"] is None)
   self.assertEqual(r["payload_match"],r["delivered"]=="A")
   self.assertLessEqual(r["barrier_wait_steps"],r["wait_cap_k"])

 def test_h1_row_oracle(self):
  for sid,(inv,base_wrong,base_delivery,wait) in H1.items():
   for path in PATHS:
    rr=self.by[path,sid]; pin=path!="use_atomic_auth"
    expected_inv="III." if not pin and sid in ("S03","S04","S05") else inv
    wrong=base_wrong if path=="pin_auto" or (path=="pin_atomic_visible" and sid in ("S08","S09","S10")) else "...."
    delivery=base_delivery
    if path!="pin_auto" and sid in ("S06","S07"): delivery="---A"
    if path in ("pin_atomic_auth","pin_atomic_barrier","use_atomic_auth") and sid in ("S08","S09","S10"): delivery="---A"
    if not pin and sid in ("S03","S04","S05"): delivery="---A"
    self.assertEqual(flags(expected_inv,"I"),[not r["authoritative_valid"] for r in rr])
    self.assertEqual(flags(wrong,"W"),[r["wrong"] for r in rr])
    self.assertEqual(payloads(delivery),[r["delivered"] for r in rr])
    self.assertEqual([int(c) for c in wait] if path=="pin_atomic_barrier" else [0]*4,[r["barrier_wait_steps"] for r in rr])
    deferred="0111" if pin and sid in ("S02","S03","S04","S05","S10") else "0000"
    self.assertEqual([int(c) for c in deferred],[r["deferred_writes"] for r in rr])

 def test_h2_row_oracle(self):
  for path,table in zip(PATHS,(AUTO,VISIBLE,AUTH,BARRIER,AUTH)):
   for sid,(delivery,wrong) in table.items():
    rr=self.by[path,sid]; inv=H2_INV[sid]
    if path=="use_atomic_auth" and sid in ("N02","X01"): inv="III."
    if path=="use_atomic_auth" and sid in ("N02","X01"): delivery="---A"
    self.assertEqual(flags(inv,"I"),[not r["authoritative_valid"] for r in rr])
    self.assertEqual(payloads(delivery),[r["delivered"] for r in rr])
    self.assertEqual(flags(wrong,"W"),[r["wrong"] for r in rr])
  for p in PATHS[:4]:
   self.assertEqual([0,1,1,1],[r["deferred_writes"] for r in self.by[p,"N02"]])
   self.assertEqual([0,4,4,4],[r["starvation_steps"] for r in self.by[p,"N02"]])
   self.assertEqual([0,1,1,1],[r["unapplied_write"] for r in self.by[p,"N02"]])
  for p in PATHS[1:4]:
   self.assertEqual([0,1,1,1],[r["release_rejected"] for r in self.by[p,"N01"]])
   self.assertEqual([0,1,1,1],[r["refs_leak"] for r in self.by[p,"N01"]])
  b=self.by["pin_atomic_barrier","X03"]
  self.assertEqual([2,2,2,0],[r["barrier_wait_steps"] for r in b])
  for f in ("barrier_timeout","rejected_by_barrier","rejected_valid"):
   self.assertEqual([1,1,1,0],[r[f] for r in b])

 def test_diagnostic_rows_and_post_u_definition(self):
  for p in PATHS:
   self.assertEqual([1]*4,[r["other_queue_converged"] for r in self.by[p,"X03"]])
   for f in ("queue_bypass","revocation_never_visible"):
    self.assertEqual([1]*4,[r[f] for r in self.by[p,"X05"]])
   self.assertEqual([-1]*4,[r["revocation_lag_steps"] for r in self.by[p,"X05"]])
   self.assertEqual([1]*4,[r["post_u_revocation"] for r in self.by[p,"X04"]])
   self.assertEqual([1]*4,[r["post_u_wrong"] for r in self.by[p,"X04"]])
  self.assertEqual(20,sum(r["post_u_wrong"] for r in self.rows))
  self.assertEqual(45,sum(r["wrong"] for r in self.rows))
  self.assertEqual(65,45+sum(r["scenario"]=="X04" for r in self.rows))

 def test_remaining_row_level_cost_and_classification_fields(self):
  for r in self.rows:
   self.assertEqual(r["missing"],r["observed_identity"] is None)
   self.assertEqual(r["reader_done"],int(r["reader_behavior"]=="normal"))
   self.assertEqual(r["revoked_delivery"],r["wrong"] and not r["identity_mismatch_delivery"]
                    and r["grant_event"] in ("revoked","future_revoke"))
   self.assertEqual(r["expired_delivery"],r["wrong"] and
                    not r["identity_mismatch_delivery"] and r["grant_event"]=="expired")
   self.assertEqual(r["barrier_timeout"],r["rejected_by_barrier"])
   if r["path"] in ("pin_atomic_auth","use_atomic_auth"):
    self.assertEqual(0,r["barrier_wait_steps"])
   if r["scenario"] not in ("S07","S08","S09","S10","N03","N04","X04","X05"):
    self.assertEqual(0,r["revocation_lag_steps"])
   if r["scenario"]!="X03": self.assertEqual(0,r["other_queue_converged"])
   if r["scenario"]!="X05":
    self.assertEqual(0,r["queue_bypass"]); self.assertEqual(0,r["revocation_never_visible"])

 def test_sql_predicates_and_release_guards(self):
  source=(ROOT/"benchmark/pin_authority.py").read_text()
  for fragment in ('pred="g.revoked_visible=0"','else "g.revoked=0"',
   'refs="" if path=="use_atomic_auth" else "AND s.refs>=1"',"g.binding='object_ref'",
   "g.target_slot=s.slot AND g.target_instance=s.instance AND g.target_generation=s.generation",
   "instance=1 AND generation=7 AND refs>0","reader_state WHERE session='R1' AND done=1"):
   self.assertIn(fragment,source)
  self.assertIn('path in ("pin_atomic_visible","pin_atomic_barrier")',source)

 def test_layer_totals(self):
  for ss,wrongs,invalids in ((set(SCENARIOS[:11]),(15,9,0,0,0),(18,18,18,18,24)),
                             (set(SCENARIOS[11:]),(12,6,0,3,0),(17,17,17,17,21))):
   for p,w,i in zip(PATHS,wrongs,invalids):
    rr=[r for r in self.rows if r["path"]==p and r["scenario"] in ss]
    self.assertEqual((w,i),(sum(r["wrong"] for r in rr),sum(not r["authoritative_valid"] for r in rr)))

 def test_capture_reproduces_bytes(self):
  with tempfile.TemporaryDirectory() as d:
   out=Path(d)/"rows"; subprocess.run([sys.executable,"-m","benchmark.pin_authority_capture",str(out)],check=True,cwd=ROOT)
   self.assertEqual(self.raw,out.read_bytes())

 def test_capture_failure_does_not_publish(self):
  with tempfile.TemporaryDirectory() as d:
   out=Path(d)/"rows"; code="import benchmark.pin_authority_capture as c; c.run=lambda:(_ for _ in ()).throw(RuntimeError('boom')); c.capture(r'%s')"%out
   with self.assertRaises(subprocess.CalledProcessError):
    subprocess.run([sys.executable,"-c",code],check=True,cwd=ROOT,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
   self.assertFalse(out.exists()); self.assertFalse(Path(str(out)+".tmp").exists())

if __name__=="__main__": unittest.main()
