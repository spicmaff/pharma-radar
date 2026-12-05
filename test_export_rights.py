"""Portable/private manifest boundary, append-only permission overlay and recovery."""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import export_rights as rights


A=hashlib.sha256(b"withdrawn bytes").hexdigest()
B=hashlib.sha256(b"entitled bytes").hexdigest()


def graph():
    def node(ident,kind,label,**params):
        return dict(id=ident,type=kind,label=label,status="accepted",version=1,data={},**params)
    sa=node("s:a","SourceSnapshot","PRIVATE_SOURCE_LABEL",hash=A,url="https://invalid.example/PRIVATE_A")
    sa["data"]={"source":"PRIVATE_ORG","locator":"PRIVATE_LOCATOR"}
    sb=node("s:b","SourceSnapshot","permitted B",hash=B,url="https://invalid.example/B")
    ea=node("link:a","EvidenceLink","PRIVATE_QUOTE")
    ea["data"]={"source_hash":A,"source_id":"s:a","claim_id":"claim:both","locator":"PRIVATE_LOCATOR"}
    eb=node("link:b","EvidenceLink","compatible distinct source")
    eb["data"]={"source_hash":B,"source_id":"s:b","claim_id":"claim:both"}
    claim=node("claim:both","ClaimVersion","PRIVATE_SHARED_CLAIM")
    claim["data"]={"fact":{"value":"PRIVATE_NUMERATOR","unit":"PRIVATE_UNIT"}}
    bind=node("bind:1","ParameterBinding","PRIVATE_BINDING")
    calc=node("calc:1","Calculation","PRIVATE_CALCULATION")
    calc["data"]={"summary":{"revenue_y1_rub":898989891},"input_hash":A,"result_hash":"PRIVATE_DIGEST"}
    decision=node("decision:1","Decision","PRIVATE_CONCLUSION")
    direct=node("claim:embedded","ClaimVersion","PRIVATE_REFERENCE")
    direct["data"]={"citations":[{"pointer":"urn:sha256:"+A}]}
    keep=node("claim:independent","ClaimVersion","permitted independent")
    pairs=[("s:a","link:a"),("link:a","claim:both"),("s:b","link:b"),("link:b","claim:both"),
           ("claim:both","bind:1"),("bind:1","calc:1"),("calc:1","decision:1"),("s:b","claim:independent")]
    return dict(asset_id="sample",as_of="2026-12-03",revision="original-fingerprint",time_basis="known",
                semantic_states=["accepted"],nodes=[sa,sb,ea,eb,claim,bind,calc,decision,direct,keep],
                edges=[dict(**{"from":a,"to":b},relation="supports") for a,b in pairs],untyped_cache="PRIVATE_CACHE")


class ExportOverlay(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.policy=self.root/"export_policy.sqlite3"
        rights.initialize(self.policy)

    def tearDown(self):
        self.temp.cleanup()

    def test_graph_descendants_are_metadata_free_and_alternative_support_is_conservative(self):
        x=graph()
        original=json.dumps(x)
        cleaned=rights.redact_graph(x,{A})
        self.assertEqual(original,json.dumps(x))
        result=json.dumps(cleaned)
        for marker in ("PRIVATE_",A,"898989891","original-fingerprint","claim:both","bind:1","calc:1","decision:1","link:b"):
            self.assertNotIn(marker,result)
        self.assertIn("claim:independent",result)
        self.assertIn(B,result)
        tomb=[n for n in cleaned["nodes"] if n["status"]=="withheld"]
        self.assertEqual(tomb,[dict(id=rights.WITHHELD_ID,type="ExportRestriction",label=rights.DENIED_LABEL,version=None,status="withheld",data={})])
        self.assertEqual({e["from"] for e in cleaned["edges"]},{"s:b"})
        self.assertEqual(rights.internal_manifest(cleaned),{rights.PRIVATE_KEY:[B]})

    def test_append_only_disjoint_decisions_no_author_wide_denial(self):
        self.assertEqual(stat.S_IMODE(self.policy.stat().st_mode),0o600)
        self.assertEqual(rights.denied_hashes(self.policy),frozenset())
        self.assertEqual(rights.deny_snapshot(A,"custodian","withdrawal 1",self.policy)["revision"],1)
        self.assertEqual(rights.deny_snapshot(A,"custodian","repeated instruction",self.policy),dict(status="already_denied",revision=1))
        self.assertEqual(rights.deny_snapshot(B,"custodian","withdrawal 2",self.policy)["revision"],2)
        with contextlib.closing(sqlite3.connect(self.policy)) as c, c:
            with self.assertRaises(sqlite3.IntegrityError):c.execute("DELETE FROM export_denial")
            with self.assertRaises(sqlite3.IntegrityError):c.execute("UPDATE export_denial SET reason='replacement'")
        self.assertEqual(rights.denied_hashes(self.policy),{A,B})
        with self.assertRaises(FileExistsError):rights.initialize(self.policy)

    def test_cash_calculation_with_entitled_and_withdrawn_parent(self):
        g=graph()
        g["edges"].append(dict(**{"from":"claim:independent","to":"calc:1"},relation="context_only"))
        r=rights.redact_graph(g,{A})
        self.assertNotIn("898989891",json.dumps(r))
        self.assertIn("permitted independent",json.dumps(r))

    def test_legacy_views_unknown_rights_and_missing_parent(self):
        initial={"format":"v2","dossier":{"notes":"PRIVATE_LEGACY"},"routes":{"picked":"PRIVATE_ROUTE"},
                 "clinical":"PRIVATE_EXTRA","knowledge":graph()}
        self.assertEqual(rights.legacy_export(initial,[])["dossier"],initial["dossier"])
        filtered=rights.legacy_export(initial,[A])
        self.assertNotIn("PRIVATE_",json.dumps(filtered))
        self.assertNotIn("clinical",filtered)
        g=graph()
        g["edges"].append({"from":"never-admitted","to":"claim:independent","relation":"supports"})
        self.assertNotIn("claim:independent",json.dumps(rights.redact_graph(g,[])))
        g["nodes"][0].pop("hash")
        self.assertNotIn("PRIVATE_SOURCE_LABEL",json.dumps(rights.redact_graph(g,[])))

    def test_old_archive_zip_csv_html_blocked_after_restore_under_current_journal(self):
        data=self.root/"radar.sqlite3";before=self.root/"radar.backup.sqlite3"
        initial=rights.redact_graph(graph(),rights.denied_hashes(self.policy))
        private=rights.internal_manifest(initial)
        published=rights.public_manifest(dict(private,asset_id="sample",schema="qa"))
        self.assertNotIn(rights.PRIVATE_KEY,json.dumps(published))
        archive=io.BytesIO()
        with ZipFile(archive,"w") as z:
            z.writestr("knowledge.csv","PRIVATE_CELL")
            z.writestr("dossier.html","<p>PRIVATE_SUMMARY</p>")
            z.writestr("manifest.json",json.dumps(published))
        with contextlib.closing(sqlite3.connect(data)) as c,contextlib.closing(sqlite3.connect(before)) as backup:
            c.execute("CREATE TABLE bundle(id INTEGER PRIMARY KEY, private TEXT, bytes BLOB)")
            c.execute("INSERT INTO bundle VALUES(1,?,?)",(json.dumps(private),archive.getvalue()));c.commit()
            c.backup(backup)
        def read(kind):
            with contextlib.closing(sqlite3.connect(data)) as c:
                manifest,payload=c.execute("SELECT private,bytes FROM bundle WHERE id=1").fetchone()
            rights.check_delivery(json.loads(manifest),self.policy)
            if kind=="zip":return payload
            with ZipFile(io.BytesIO(payload)) as z:return z.read({"html":"dossier.html","csv":"knowledge.csv"}[kind])
        self.assertTrue(read("zip").startswith(b"PK"));self.assertEqual(read("csv"),b"PRIVATE_CELL")
        rights.deny_snapshot(A,"custodian","redistribution suspended",self.policy)
        with contextlib.closing(sqlite3.connect(data)) as c:c.execute("DELETE FROM bundle");c.commit()
        with contextlib.closing(sqlite3.connect(before)) as source,contextlib.closing(sqlite3.connect(data)) as target:source.backup(target)
        for variant in ("zip","csv","html"):
            with self.assertRaises(rights.DeliveryWithdrawn) as ex:read(variant)
            self.assertEqual(ex.exception.status,410)
        self.assertEqual(rights.denied_hashes(self.policy),{A})
        new=rights.internal_manifest(rights.redact_graph(graph(),rights.denied_hashes(self.policy)))
        self.assertIsNone(rights.check_delivery(new,self.policy))

    def test_release_builder_actual_archive_receipt_members_and_raw_decision(self):
        release=Path(__file__).resolve().parents[1]/"release"
        with patch.object(sys,"path",list(sys.path)+[str(release)]):
            try:
                import dossier_export
                import store
                import evidence_chain as chain
            except ModuleNotFoundError as e:
                if e.name not in ("dossier_export","store","evidence_chain"):raise
                self.skipTest("Run with staged release on PYTHONPATH to exercise the package builder")
            req={"asset_id":"fixture","request_id":"before-denial"}
            with patch.object(store,"DATA",self.root):
                store.init()
                with store.db(True) as c:
                    c.execute("INSERT INTO asset(id,name,payload) VALUES('fixture','fixture','{}')")
                    chain.init(c)
                    hashes=[]
                    for index,tag in enumerate(("PRIVATE_A","PERMITTED_B")):
                        body=("synthetic payload "+tag).encode()
                        digest=store.sha(body)
                        hashes.append(digest)
                        c.execute("INSERT INTO snapshot VALUES(?,?,?)",(digest,body,"text/plain"))
                        c.execute("INSERT INTO observation VALUES(?,?,?,?,?,?,?)",("obs-"+str(index),"fixture","Fixture mock",
                            "https://example.invalid/"+tag,digest,store.now(),store.dump({"locator":tag})))
                    claim=chain.node(c,"fixture","ClaimVersion","c1","PRIVATE_CLAIM",{"fact":{"value":"PRIVATE_VALUE"}},
                                     "accepted",[("s:obs-0","support"),("s:obs-1","support")])
                    calculation=chain.node(c,"fixture","Calculation","n1","PRIVATE_CALC",{"summary":{"revenue_y1_rub":898989891}},
                                           "conditional",[(claim,"derived_from")])
                    chain.node(c,"fixture","Decision","d1","PRIVATE_DECISION",{"reason":"PRIVATE_REASON"},"conditional",[(calculation,"informs")])
                initial=dossier_export.create(req)
                self.assertNotIn(rights.PRIVATE_KEY,initial["manifest"])
                self.assertTrue(dossier_export.read(initial["id"],"zip")[0].startswith(b"PK"))
                # Back up to an independent file before issuing any export denial.
                db=self.root/"radar.sqlite3";before=self.root/"pre_denial.sqlite3"
                with contextlib.closing(sqlite3.connect(db)) as origin,contextlib.closing(sqlite3.connect(before)) as dest:origin.backup(dest)
                rights.deny_snapshot(hashes[0],"synthetic-review","fixture redistribution restriction",self.policy)
                for fmt in ("zip","csv","html"):
                    with self.assertRaises(rights.DeliveryWithdrawn):dossier_export.read(initial["id"],fmt)
                with self.assertRaises(rights.DeliveryWithdrawn):dossier_export.create(req)
                with self.assertRaises(rights.DeliveryWithdrawn):rights.check_delivery({rights.PRIVATE_KEY:[hashes[0]]},self.policy)
                with contextlib.closing(sqlite3.connect(before)) as origin,contextlib.closing(sqlite3.connect(db)) as dest:origin.backup(dest)
                with self.assertRaises(rights.DeliveryWithdrawn):dossier_export.read(initial["id"],"html")
                new=dossier_export.create(dict(req,request_id="after-denial"))
                import io
                with ZipFile(io.BytesIO(dossier_export.read(new["id"],"zip")[0])) as z:
                    for member in z.namelist():
                        contents=z.read(member)
                        for marker in (b"PRIVATE_",hashes[0].encode(),b"898989891",rights.PRIVATE_KEY.encode()):
                            self.assertNotIn(marker,contents,(member,marker))
                    self.assertIn(b"PERMITTED_B",z.read("sources.json"))
                    self.assertIn(b"ExportRestriction",z.read("knowledge.json"))
                self.assertIsNone(rights.check_delivery({rights.PRIVATE_KEY:[hashes[1]]},self.policy))

    def test_previous_untracked_manifest_only_safe_if_policy_empty(self):
        rights.check_delivery({"schema":"old"},self.policy)
        rights.deny_snapshot(A,"admin","no redistribution",self.policy)
        for legacy in ({},{"schema":"old"},{rights.PRIVATE_KEY:"string"},{rights.PRIVATE_KEY:["bad"]}):
            with self.assertRaises(rights.DeliveryWithdrawn):rights.check_delivery(legacy,self.policy)

    def test_fail_closed_missing_corrupt_symlink_acl_and_rewritten_journal(self):
        with self.assertRaises(rights.PolicyUnavailable):rights.check_delivery({},self.root/"missing.sqlite3")
        self.assertFalse((self.root/"missing.sqlite3").exists())
        bad=self.root/"bad.sqlite3";bad.write_bytes(b"corrupt");os.chmod(bad,0o600)
        with self.assertRaises(rights.PolicyUnavailable):rights.denied_hashes(bad)
        sym=self.root/"sym.sqlite3";sym.symlink_to(self.policy)
        with self.assertRaises(rights.PolicyUnavailable):rights.denied_hashes(sym)
        os.chmod(self.policy,0o644)
        with self.assertRaises(rights.PolicyUnavailable):rights.denied_hashes(self.policy)
        os.chmod(self.policy,0o600)
        rights.deny_snapshot(A,"admin","closed",self.policy)
        with contextlib.closing(sqlite3.connect(self.policy)) as c, c:
            c.execute("DROP TRIGGER export_denial_no_update")
            c.execute("UPDATE export_denial SET reason='tampered'")
            c.execute(rights.DDL["export_denial_no_update"])
        with self.assertRaises(rights.PolicyUnavailable):rights.check_delivery({},self.policy)


if __name__=="__main__":
    unittest.main()
