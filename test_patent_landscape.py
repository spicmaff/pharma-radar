"""Public October 2026 FDA projection plus deliberately synthetic edge-case archives."""
from copy import deepcopy
from contextlib import closing
import csv
from io import BytesIO, StringIO
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile, ZIP_DEFLATED

import patent_landscape as p


# Independently transcribed from inspection of the original FDA data files. The
# FDA approval package independently identifies the NDA/ingredient/trade name.
EXPECTED_NUMBERS={"11760760","10654855","10039766","8101623","12252495","11236095","9492453","10059714","9487525"}
MATCH=[["CAPIVASERTIB","TABLET;ORAL","TRUQAP","ASTRAZENECA","160MG","N","218197","001","","Nov 16, 2023","Yes","No","RX","ASTRAZENECA PHARMACEUTICALS LP"]]
PAT=[["N","218197","001","8101623","Mar 10, 2030","Y","Y","U-3762","","Dec 13, 2023"]]
CAPTURE="2026-12-03T23:50:00Z"


def archive(products=MATCH,patents=PAT,excl=None,extra=None):
    rows={"products.txt":products,"patent.txt":patents,"exclusivity.txt":excl or []}
    io=BytesIO()
    with ZipFile(io,"w",ZIP_DEFLATED) as z:
        for name,items in rows.items():
            text=StringIO(newline="");csv.writer(text,delimiter="~").writerows([p.HEADERS[name]]+items)
            z.writestr(name,text.getvalue())
        if extra is not None:z.writestr(extra,b"not permitted")
    return io.getvalue()


class OrangeBook(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.db=Path(self.temp.name)/"test.sqlite3"
        sqlite3.connect(self.db).close()
    def tearDown(self):
        self.temp.cleanup()

    def test_exact_frozen_public_data_and_independent_application_fields(self):
        result=p.status("capivasertib",as_of="2026-12-04",db_path=self.db)
        self.assertEqual(result["status"],"listed")
        self.assertEqual(result["application_no"],"218197")
        self.assertEqual(result["snapshot"]["edition"],"2026-10")
        self.assertEqual(result["snapshot"]["compressed_bytes"],1104034)
        self.assertEqual(result["snapshot"]["transport_sha256"],"d4dbc9d85df4fbd78c5e448f130a55b05054f529d2054a46df10735437792241")
        self.assertEqual(result["snapshot"]["projection_sha256"],"6427a2be420e95a7ae28c47697902848db09f5f21735c6458dcdd1a42fe601fc")
        self.assertEqual([(i["product_no"],i["strength"],i["approval_date"]) for i in result["products"]],
                         [("001","160MG","2023-11-16"),("002","200MG","2023-11-16")])
        self.assertEqual(result["summary"],dict(product_count=2,patent_row_count=20,distinct_patents=9,use_codes=["U-3762","U-4559"],exclusivity_row_count=4))
        for product in ("001","002"):
            records=[r for r in result["patents"] if r["product_no"]==product]
            self.assertEqual({r["patent_number"] for r in records},EXPECTED_NUMBERS)
            self.assertEqual([r["reported_expiry"] for r in records if r["patent_number"]=="8101623"],["2030-03-10"])
            self.assertEqual({r["use_code"] for r in records if r["patent_number"]=="10039766"},{"U-3762","U-4559"})
            self.assertEqual({(r["code"],r["reported_expiry"]) for r in result["exclusivities"] if r["product_no"]==product},{("NCE","2028-11-16"),("I-991","2029-06-12")})
        self.assertIsNone(result["snapshot"]["publication_time"])
        self.assertEqual(result["russia"]["status"],"unresolved")

    def test_asof_biologics_unconfigured_and_no_absence_inference(self):
        for asset in ("lecanemab","donanemab"):
            with patch.object(p,"_fetch",side_effect=AssertionError("unexpected network")):
                r=p.refresh(asset,db_path=self.db)
            self.assertEqual(r["status"],"out_of_scope_biologic")
            self.assertIsNone(r["summary"]["distinct_patents"])
            self.assertEqual(r["source_docs"]["purple_book"],p.PURPLE)
        self.assertEqual(p.status("unknown",db_path=self.db)["status"],"unsupported_asset")
        self.assertEqual(p.status("capivasertib","2023-11-16T23:00:00Z",self.db)["status"],"not_captured")
        self.assertIsNone(p.status("capivasertib","2023-11-16T23:00:00Z",self.db)["snapshot"])

    def test_fixed_table_join_and_date_types(self):
        other=deepcopy(MATCH[0]);other[6]="000001"
        otherpat=deepcopy(PAT[0]);otherpat[1]="000001"
        record=p.decode_zip("capivasertib",archive(MATCH+[other],PAT+[otherpat]),CAPTURE,"2026-10","2026-11-13T16:03:15Z")
        self.assertEqual(len(record["products"]),1)
        self.assertEqual(record["patents"][0]["submitted_to_fda"],"2023-12-13")
        self.assertIsNone(record["patents"][0]["delist_request_flag"])
        self.assertEqual(record["patents"][0]["reported_expiry"],"2030-03-10")
        self.assertNotEqual(record["snapshot"]["as_observed_at"],record["snapshot"]["source_last_modified"])

    def test_retraction_observed_without_legal_conclusion(self):
        x=p.decode_zip("capivasertib",archive(MATCH,[]),"2026-12-04T00:00:00Z","2026-11")
        with patch.object(p,"_fetch",return_value=x):
            p.refresh("capivasertib",db_path=self.db)
        r=p.status("capivasertib","2026-12-05",self.db)
        self.assertEqual(r["status"],"observed_no_patent_rows")
        self.assertTrue(r["change"]["no_longer_listed"])
        self.assertEqual(r["russia"]["status"],"unresolved")
        no=p.decode_zip("capivasertib",archive([],[]),"2026-12-05T00:00:00Z","2026-11")
        with patch.object(p,"_fetch",return_value=no):p.refresh("capivasertib",db_path=self.db)
        self.assertEqual(p.status("capivasertib","2026-12-06",self.db)["status"],"no_matching_product")

    def test_same_keys_show_changed_dates_flags_and_product_and_exclusivity_changes(self):
        excl=[["N","218197","001","NCE","Nov 16, 2028"],["N","218197","001","I-991","Jun 12, 2029"]]
        one=p.decode_zip("capivasertib",archive(MATCH,PAT,excl),"2026-12-04","2026-11")
        changedpat=deepcopy(PAT);changedpat[0][4]="Mar 11, 2030";changedpat[0][8]="Y"
        changedexcl=deepcopy(excl);changedexcl[0][4]="Nov 17, 2028";changedexcl[1][3]="NEW-TEST"
        changedproduct=deepcopy(MATCH);changedproduct[0][11]="Yes"
        for day in range(5,18):
            newer=p.decode_zip("capivasertib",archive(changedproduct,changedpat,changedexcl),f"2026-12-{day:02d}","2026-11")
            for entry in ([one,newer] if day==5 else [newer]):
                with patch.object(p,"_fetch",return_value=entry):p.refresh("capivasertib",self.db)
        change=p.status("capivasertib","2026-12-18",self.db)["change"]
        self.assertEqual(change["previous_projection_sha256"],one["snapshot"]["projection_sha256"])
        self.assertEqual(change["newly_listed"],[])
        self.assertEqual(change["no_longer_listed"],[])
        self.assertEqual(change["patents"]["modified"],[dict(key={"product_no":"001","patent_number":"8101623","use_code":"U-3762"},fields={
            "delist_request_flag":{"previous":None,"observed":"Y"},
            "reported_expiry":{"previous":"2030-03-10","observed":"2030-03-11"}})])
        self.assertEqual(change["products"]["modified"][0]["fields"],{"reference_standard":{"previous":"No","observed":"Yes"}})
        self.assertEqual(change["exclusivities"]["modified"][0]["fields"]["reported_expiry"]["observed"],"2028-11-17")
        self.assertEqual([r["code"] for r in change["exclusivities"]["added"]],["NEW-TEST"])
        self.assertEqual([r["code"] for r in change["exclusivities"]["no_longer_listed"]],["I-991"])
        self.assertEqual(p.status("capivasertib","2026-12-04",self.db)["snapshot"],one["snapshot"])

    def test_older_or_unversioned_delivery_keeps_newest_edition_and_leaves_audit(self):
        current=p.decode_zip("capivasertib",archive(),"2026-12-04","2026-11")
        with patch.object(p,"_fetch",return_value=current):p.refresh("capivasertib",self.db)
        for edition,code in (("2026-09","source_edition_regression"),(None,"source_edition_unverified")):
            old=p.decode_zip("capivasertib",archive(MATCH,[]),"2026-12-05",edition)
            with patch.object(p,"_fetch",return_value=old):r=p.refresh("capivasertib",self.db)
            self.assertEqual(r["status"],code)
            self.assertEqual(r["received_transport_sha256"],old["snapshot"]["transport_sha256"])
        result=p.status("capivasertib","2026-12-06",self.db)
        self.assertEqual(result["snapshot"],current["snapshot"])
        with closing(sqlite3.connect(self.db)) as c:
            self.assertEqual(c.execute("select count(*) from ob_source_notice").fetchone()[0],2)
            self.assertEqual(c.execute("select count(*) from ob_capture").fetchone()[0],1)

    def test_ambiguous_stable_row_or_same_clock_rejected(self):
        changed=deepcopy(PAT[0]);changed[8]="Y"
        with self.assertRaises(ValueError):p.decode_zip("capivasertib",archive(MATCH,PAT+[changed]),CAPTURE)
        one=p.decode_zip("capivasertib",archive(),CAPTURE,"2026-11")
        two=p.decode_zip("capivasertib",archive(MATCH,[changed]),CAPTURE,"2026-11")
        for _ in range(2):
            with patch.object(p,"_fetch",return_value=one):p.refresh("capivasertib",self.db)
        with patch.object(p,"_fetch",return_value=two),self.assertRaises(ValueError):p.refresh("capivasertib",self.db)
        self.assertEqual(p.status("capivasertib","2026-12-04",self.db)["snapshot"],one["snapshot"])

    def test_unavailable_never_writes_or_zeroes_previous(self):
        with patch.object(p,"_fetch",side_effect=TimeoutError()):
            r=p.refresh("capivasertib",db_path=self.db)
        self.assertEqual(r["status"],"source_unavailable")
        self.assertIn(r["last_known_status"],("listed","not_captured"))
        with closing(sqlite3.connect(self.db)) as c:
            self.assertIsNone(c.execute("select 1 from sqlite_schema where name='ob_capture'").fetchone())

    def test_refuse_unexpected_members_identity_and_unjoinable_patents(self):
        for path in ("../outside.txt","subdir/products.txt","unexpected.py"):
            with self.assertRaises(ValueError):p.decode_zip("capivasertib",archive(extra=path),CAPTURE)
        wrong=deepcopy(MATCH);wrong[0][2]="different brand"
        with self.assertRaises(ValueError):p.decode_zip("capivasertib",archive(wrong),CAPTURE)
        with self.assertRaises(ValueError):p.decode_zip("capivasertib",archive([],PAT),CAPTURE)
        with self.assertRaises(ValueError):p.decode_zip("capivasertib",archive(MATCH*2,PAT),CAPTURE)
        with self.assertRaises(ValueError):p.decode_zip("capivasertib",b"x"*(p.CAP_COMPRESSED+1),CAPTURE)
        flagged=deepcopy(PAT);flagged[0][8]="Y"
        self.assertEqual(p.decode_zip("capivasertib",archive(MATCH,flagged),CAPTURE)["patents"][0]["delist_request_flag"],"Y")


if __name__=="__main__":
    unittest.main()
