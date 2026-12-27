"""Independent oracle and evidence checks for pin-scope."""
from itertools import product
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from benchmark import pin_scope as experiment
from benchmark import pin_scope_capture as capture

PATHS=("pin_auto","pin_cond_release","pin_atomic_use","pin_atomic_cond","use_atomic")
CUTS=("before_v","after_v","after_r","after_u")
SCENARIOS=tuple([f"S{i:02d}" for i in range(1,13)]+[f"N{i:02d}" for i in range(1,5)]+["X01","X02"])

class PinScopeTest(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.archive=Path(experiment.__file__).with_name("pin-scope-results.jsonl")
  cls.rows=[json.loads(x) for x in cls.archive.read_bytes().splitlines()]
  cls.index={(r["path"],r["scenario"],r["cut"]):r for r in cls.rows}

 def test_matrix_and_byte_reproduction(self):
  self.assertEqual(len(self.rows),360)
  self.assertEqual(set(self.index),set(product(PATHS,SCENARIOS,CUTS)))
  self.assertEqual([r["case_id"] for r in self.rows],
    [f"{s}:{p}:{c}" for p in PATHS for s in SCENARIOS for c in CUTS])
  with tempfile.TemporaryDirectory() as tmp:
   output=Path(tmp)/"rows"; capture.capture(output)
   self.assertEqual(output.read_bytes(),self.archive.read_bytes())
   with self.assertRaises(FileExistsError): capture.capture(output)

 def test_capture_aborts_without_publishing(self):
  with tempfile.TemporaryDirectory() as tmp:
   for fake in ([{}],[{}]*361,[{"x":"z"*1048576}]*360):
    output=Path(tmp)/str(len(fake))
    with patch.object(capture,"run",return_value=fake):
     with self.assertRaises(RuntimeError): capture.capture(output)
    self.assertFalse(output.exists())

 def test_hard_coded_schedule_oracle(self):
  # This table and the rules below deliberately do not import scenario/final constants.
  events={
   "S01":("none","valid","normal"),"S02":("move","valid","normal"),
   "S03":("delete","valid","normal"),"S04":("rebind","valid","normal"),
   "S05":("recreate","valid","normal"),"S06":("none","expired","normal"),
   "S07":("none","revoked","normal"),"S08":("none","delayed","normal"),
   "S09":("none","delayed","normal"),"S10":("recreate","expired","normal"),
   "S11":("none","reissued","normal"),"S12":("move","revoked","normal"),
   "N01":("rebind","valid","normal"),"N02":("delete","valid","crash"),
   "N03":("rebind","revoked","crash"),"N04":("none","revoked","crash"),
   "X01":("reuse","valid","normal"),"X02":("rebind","slot_only","normal")}
  identity_writes={"move","delete","rebind","recreate","reuse"}
  uncooperative={"N01","N03"}
  invalid_now={"S06","S07","S10","S12","N03","N04"}
  delayed={"S08","S09"}
  for (path,sid,cut),row in self.index.items():
   identity,grant,reader=events[sid]; pinned=path!="use_atomic"
   event_before_u=cut!="after_u"
   held=pinned and not (cut=="before_v" and identity in identity_writes-{"move"})
   blocked=held and identity in identity_writes and sid not in uncooperative and cut in ("after_v","after_r","after_u")
   identity_bad=event_before_u and identity in identity_writes-{"move"} and not blocked
   grant_bad=event_before_u and sid in invalid_now|delayed
   valid=not identity_bad and not grant_bad
   if sid=="X02" and event_before_u: valid=False
   atomic=path in ("pin_atomic_use","pin_atomic_cond","use_atomic")
   guard_bad=event_before_u and grant in {"expired","revoked","slot_only"}
   if atomic: delivered="A" if not identity_bad and not guard_bad else None
   elif held: delivered=None if event_before_u and identity=="delete" and not blocked else (("A" if identity=="recreate" else "B") if identity_bad else "A")
   else: delivered=None
   self.assertEqual(row["authoritative_valid"],valid,row["case_id"])
   self.assertEqual(row["delivered"],delivered,row["case_id"])
   self.assertEqual(row["wrong"],delivered is not None and (not valid or delivered!="A"))
   self.assertEqual(row["rejected_valid"],valid and delivered is None)
   self.assertEqual(row["deferred_writes"],int(blocked))
   self.assertEqual(row["reader_done"],int(reader=="normal"))
   releases=held and reader=="normal"
   changed_before_release=cut in ("after_v","after_r","after_u") and identity in identity_writes and sid in uncooperative
   conditional=path in ("pin_cond_release","pin_atomic_cond")
   release_rejected=releases and conditional and changed_before_release
   cross_release=releases and not conditional and changed_before_release
   refs_leak=held and (reader=="crash" or release_rejected)
   starvation=4 if held and reader=="crash" and identity in identity_writes and sid not in uncooperative and cut!="before_v" else 0
   unapplied=held and identity in identity_writes and reader=="crash" and sid not in uncooperative and cut!="before_v"
   self.assertEqual(row["release_rejected"],int(release_rejected),row["case_id"])
   self.assertEqual(row["refs_leak"],int(refs_leak),row["case_id"])
   self.assertEqual(row["hold_steps"],(1 if reader=="normal" else 4) if held else 0,row["case_id"])
   self.assertEqual(row["starvation_steps"],starvation,row["case_id"])
   self.assertEqual(row["cross_incarnation_release"],int(cross_release),row["case_id"])
   self.assertEqual(row["unapplied_write"],int(unapplied),row["case_id"])

  normal_scope=[r for r in self.rows if r["category"]=="in_scope_visible" and r["reader_behavior"]=="normal"]
  self.assertFalse(any(r["unapplied_write"] for r in normal_scope))

 def test_h1_concrete_assertions(self):
  scope=[r for r in self.rows if r["category"]=="in_scope_visible"]
  for path in ("pin_atomic_cond","use_atomic"):
   rows=[r for r in scope if r["path"]==path]
   self.assertFalse(any(r["wrong"] or r["rejected_valid"] or r["refs_leak"] for r in rows))
  self.assertEqual(sum(r["wrong"] for r in scope if r["path"]=="pin_auto"),
                   sum(r["wrong"] for r in scope if r["path"]=="pin_cond_release"))

 def test_h2_frozen_observations_and_counterexamples(self):
  for sid in ("S08","S09"):
   for path in PATHS:
    for cut in CUTS[:3]:
     r=self.index[path,sid,cut]; self.assertTrue(r["wrong"]); self.assertEqual(r["delayed_revocation_visible_after_release"],1)
  for sid in ("N01","N03"):
   for cut in ("after_v","after_r"):
    self.assertEqual(self.index["pin_atomic_cond",sid,cut]["wrong"],False)
  for cut in ("after_v","after_r"):
   self.assertEqual(self.index["pin_auto","N01",cut]["cross_incarnation_release"],1)
   self.assertEqual(self.index["pin_cond_release","N01",cut]["release_rejected"],1)
   self.assertEqual(self.index["pin_auto","N03",cut]["cross_incarnation_release"],0) # crash means no release
   self.assertEqual(self.index["pin_cond_release","N03",cut]["release_rejected"],0)
   self.assertEqual(self.index["pin_auto","N02",cut]["starvation_steps"],4)
   self.assertEqual(self.index["pin_auto","N04",cut]["starvation_steps"],0) # no writer
  self.assertFalse(any(r["wrong"] for r in self.rows if r["scenario"]=="X01"))
  self.assertTrue(any(r["wrong"] for r in self.rows if r["scenario"]=="X02"))

if __name__=="__main__": unittest.main()
