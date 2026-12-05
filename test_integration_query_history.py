from pathlib import Path
import json,os,tempfile,unittest
from unittest.mock import patch
import query_engine,query_history
class QueryHistoryTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
  self.p=patch.object(query_engine.store,"DATA",self.root);self.p.start()
 def tearDown(self):self.p.stop();self.tmp.cleanup()
 def record(self,i,**kw):
  return dict(id=f"{i:032x}",question=f"Вопрос {i}",created="2026-12-04T12:00:00+00:00",speed="full",state="done",**kw)
 def test_ordinary_save_builds_small_metadata_and_read_is_immutable(self):
  x=self.record(1);x["items"]=[{"text":"x"*100000}]
  query_engine.save(x);saved=query_engine.path(x["id"]).read_bytes()
  index=self.root/"question-history"/(x["id"]+".json")
  self.assertLess(index.stat().st_size,4096)
  result=query_engine.dispatch("history",{})
  self.assertEqual(result["items"][0]["question"],x["question"])
  self.assertNotIn("items",result["items"][0]);self.assertEqual(query_engine.path(x["id"]).read_bytes(),saved)
 def test_history_keeps_followup_and_replay_links(self):
  query_engine.save(self.record(1))
  query_engine.save(self.record(2,parent=f"{1:032x}",replay_of=f"{1:032x}"))
  rows=query_engine.dispatch("history",{})["items"]
  x=next(v for v in rows if v["id"]==f"{2:032x}")
  self.assertEqual(x["parent"],f"{1:032x}");self.assertEqual(x["replay_of"],f"{1:032x}")
 def test_legacy_and_pagination_keep_original_queries(self):
  for i in range(1,4):
   p=query_engine.path(f"{i:032x}");query_engine.write_record(p,self.record(i))
   os.utime(p,(i,i))
  first=query_engine.dispatch("history",{"limit":2})
  self.assertEqual([v["id"] for v in first["items"]],[f"{3:032x}",f"{2:032x}"])
  self.assertTrue(first["has_more"])
  last=query_engine.dispatch("history",{"offset":2,"limit":2})
  self.assertEqual(last["items"][0]["id"],f"{1:032x}");self.assertFalse(last["has_more"])
  self.assertFalse((self.root/"question-history").exists())
 def test_symlink_and_invalid_identity_not_read(self):
  external=self.root/"external.json";external.write_text(json.dumps(self.record(1)))
  folder=self.root/"questions";folder.mkdir()
  (folder/(f"{1:032x}"+".json")).symlink_to(external)
  query_engine.write_record(folder/(f"{2:032x}"+".json"),self.record(3))
  result=query_engine.dispatch("history",{})
  self.assertEqual(result["items"],[]);self.assertEqual(result["unavailable"][0]["reason"],"unreadable_metadata")
  for params in ({"limit":51},{"offset":-1},{"limit":True}):
   with self.assertRaises(ValueError):query_engine.dispatch("history",params)
 def test_corrupt_legacy_types_do_not_break_history(self):
  folder=self.root/"questions";folder.mkdir()
  (folder/(f"{1:032x}"+".json")).write_text("[]")
  x=self.record(2);x.update(speed={"broken":True},lane=45,created={},parent="../outside")
  query_engine.write_record(folder/(x["id"]+".json"),x)
  result=query_engine.dispatch("history",{})
  self.assertEqual(len(result["items"]),1)
  row=result["items"][0]
  self.assertIsNone(row["speed"]);self.assertIsNone(row["created"]);self.assertIsNone(row["parent"])
  self.assertTrue(result["unavailable"])
 def test_existing_temporary_symlink_cannot_overwrite_other_file(self):
  victim=self.root/"victim";victim.write_text("unchanged")
  folder=self.root/"question-history";folder.mkdir()
  (folder/(f"{1:032x}"+".tmp")).symlink_to(victim)
  query_engine.save(self.record(1))
  self.assertEqual(victim.read_text(),"unchanged")
  self.assertFalse((folder/(f"{1:032x}"+".json")).is_symlink())
  self.assertEqual(query_engine.dispatch("history",{})["items"][0]["id"],f"{1:032x}")
 def test_index_failure_is_observable_and_primary_still_available(self):
  elsewhere=self.root/"elsewhere";elsewhere.mkdir()
  (self.root/"question-history").symlink_to(elsewhere,target_is_directory=True)
  with self.assertLogs("query_engine",level="WARNING") as logs:query_engine.save(self.record(1))
  self.assertTrue(logs.output);self.assertEqual(query_engine.read(f"{1:032x}")["question"],"Вопрос 1")
  self.assertEqual(list(elsewhere.iterdir()),[])
  result=query_engine.dispatch("history",{})
  self.assertEqual(result["items"][0]["question"],"Вопрос 1")
  self.assertEqual(result["unavailable"][0]["reason"],"unsafe_history_directory")
if __name__=="__main__":unittest.main()
