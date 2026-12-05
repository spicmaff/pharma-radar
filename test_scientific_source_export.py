"""Engineering transport fixtures; no patient, efficacy or benchmark truth invented."""
import base64
from copy import deepcopy
from html.parser import HTMLParser
from io import BytesIO
import json
import os
from pathlib import Path
import socket
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import decision_context
import decision_export
import decision_hub as hub
import dossier_export
import publication_evidence_runtime as publication
import scientific_source_export as view
from quality_check import digest
from test_publication_evidence_runtime import admitted, card, compiled, xml


class Tags(HTMLParser):
    def __init__(self, value):
        super().__init__()
        self.tags=[]
        self.attrs=[]
        self.feed(value)
    def handle_starttag(self,tag,attrs):
        self.tags.append(tag)
        self.attrs.extend(attrs)


def regulatory_projection(attack=False):
    """Manufactured display contract only; never used as production evidence."""
    quote = '<img src=x onerror="alert(1)"> [click](javascript:alert(1))' if attack else "ENGINEERING ONLY: Example disease."
    url = "javascript:alert(1)" if attack else "https://www.fda.gov/example-engineering"
    citation=dict(source_quote=quote,source_locator="Engineering document p.1",source_sha256="b"*64,source_url=url)
    row=dict(source_event_id="engineering-event",source_record_id="engineering-record",
             proper_name="Engineering product",name_basis="FDA proper name; WHO INN status not independently verified",
             brand=None,bla="ENGINEERING",original_approval_date="2012-06-01",regulatory_jurisdiction="US",
             original_indication=dict(text=quote,evidence=[citation]),original_action=citation,
             source_documents=[dict(role="engineering original letter",url=url,sha256="b"*64,
                                    fetched_at="2026-12-04T20:00:00+00:00")],
             associated_ncts=[dict(nct="NCT00000001",relation="original_review_associated_trial_link",
                                  clinical_effect_attribution=False)],
             proof_sha256="a"*64,event_sha256="c"*64,source_snapshot_sha256="b"*64,
             clinical_effect_inferred=False,historical_web_version_established=False)
    return dict(schema="card-regulatory-evidence/1",records=[row],held=[],
                coverage=[dict(source="engineering",status="budget_exhausted",processed=1,found=55,remaining=54,complete=False)],
                clinical_effect_inferred=False,manufacturing_equivalence=False,rights_inferred=False,
                historical_web_version_established=False,
                receipt=dict(projected_records=1,result_sha256=digest([row])))


class SourceBoundExport(unittest.TestCase):
    def setUp(self):
        self.network=patch.object(socket.socket,"connect",side_effect=AssertionError("Export must be offline"))
        self.guard=self.network.start()
        self.addCleanup(self.network.stop)

    def publication_card(self,body=None):
        c=compiled()
        return publication.attach_publications(card(c),admitted(c,body),c)

    def test_source_ratio_has_original_locator_and_unknown_orientation(self):
        a=self.publication_card()
        html=view.render_html(a)
        self.assertIn("PMID 900000001",html)
        self.assertIn("HR 0.62",html)
        self.assertIn("95.0% ДИ 0.41 … 0.93",html)
        self.assertIn("not_verified",html)
        self.assertIn("клиническая польза не установлена",html)
        self.assertIn("AbstractText[2]",html)
        self.assertIn(a["publication_evidence"]["snapshots"][0]["sha256"],html)
        self.assertIn("2012-06-01",html)
        self.assertIn("2026-12-04",html)
        self.assertNotIn("raw_base64",html)
        self.assertNotIn(a["publication_evidence"]["snapshots"][0]["raw_base64"],html)
        self.assertEqual(self.guard.call_count,0)

    def test_tampered_bytes_and_reported_values_are_suppressed(self):
        a=self.publication_card()
        for kind in ("bytes","number","scope"):
            changed=deepcopy(a)
            if kind=="bytes":
                changed["publication_evidence"]["snapshots"][0]["raw_base64"]=base64.b64encode(xml().replace(b"0.62",b"0.22")).decode()
            elif kind=="number":
                changed["clinical_intelligence"]["claims"][0]["value"]["estimate"]=0.22
            else:
                changed["publication_evidence"]["compiled"]["retrieval"]["conditions"]=["Other condition"]
            with self.subTest(kind=kind):
                self.assertIsNone(view.clinical_contract_for_export(changed))
                html=view.render_html(changed)
                self.assertNotIn("HR 0.62",html)
                self.assertNotIn("HR 0.22",html)
                self.assertIn("не показаны",html)

    def test_source_bound_publication_title_and_markdown_are_escaped(self):
        title='Examplemab maintenance in Example disease <img src=x onerror="alert(1)"> [click](javascript:alert(1))'
        a=self.publication_card(xml(title=title))
        self.assertTrue(view.publication_status(a)["valid"])
        html=view.render_html(a)
        tags=Tags(html)
        self.assertNotIn("img",tags.tags)
        self.assertNotIn("script",tags.tags)
        self.assertFalse(any(k.startswith("on") for k,v in tags.attrs))
        self.assertIn("&lt;img",html)
        md=view.render_markdown(a)
        self.assertNotIn("<img",md)
        self.assertNotIn("[click](javascript:",md)
        self.assertIn(r"\[click\]\(javascript:",md)
        self.assertEqual(self.guard.call_count,0)

    def test_publication_ratio_absence_is_explicit_unknown(self):
        a=self.publication_card(xml(results="No numerical results were reported."))
        html=view.render_html(a)
        self.assertIn("HR/RR/OR с интервалом: не установлено",html)
        self.assertNotIn("HR 0.",html)

    def test_regulatory_source_projection_preserves_coverage_and_no_effect(self):
        a={"regulatory_evidence":regulatory_projection()}
        html=view.render_html(a)
        self.assertIn("Engineering product",html)
        self.assertIn("WHO INN отдельно не установлен",html)
        self.assertIn("BLA: ENGINEERING",html)
        self.assertIn("2012-06-01",html)
        self.assertIn("Торговое название: не установлено",html)
        self.assertIn("остаток 54",html)
        self.assertIn("полнота этого канала не подтверждена",html)
        self.assertIn("NCT00000001",html)
        self.assertIn("эффект препарата из этой связи не выводится",html)
        self.assertIn("исходные FDA байты при экспорте повторно не загружались",html)

    def test_regulatory_mutation_and_wrong_selected_event_are_held(self):
        base=regulatory_projection()
        for kind in ("receipt","quote","hash","inputs","malformed"):
            a={"regulatory_evidence":deepcopy(base)}
            r=a["regulatory_evidence"]["records"][0]
            if kind=="receipt":
                a["regulatory_evidence"]["receipt"]["result_sha256"]="0"*64
            elif kind=="quote":
                r["original_indication"]["text"]="Unbound changed indication"
                a["regulatory_evidence"]["receipt"]["result_sha256"]=digest([r])
            elif kind=="hash":
                r["original_indication"]["evidence"][0]["source_sha256"]="e"*64
                a["regulatory_evidence"]["receipt"]["result_sha256"]=digest([r])
            elif kind=="inputs":
                a["inputs"]=[dict(name="Wrong product")]
            else:
                r["original_indication"]["evidence"]=["invalid"]
                a["regulatory_evidence"]["receipt"]["result_sha256"]=digest([r])
            with self.subTest(kind=kind):
                html=view.render_html(a)
                self.assertIn("не прошла проверку",html)
                self.assertNotIn("BLA: ENGINEERING",html)

    def test_regulatory_xss_and_unsafe_urls_never_become_links(self):
        a={"regulatory_evidence":regulatory_projection(attack=True)}
        html=view.render_html(a)
        tags=Tags(html)
        self.assertNotIn("img",tags.tags)
        self.assertNotIn("script",tags.tags)
        self.assertFalse(any(k.startswith("on") or (k=="href" and v.startswith("javascript:")) for k,v in tags.attrs))
        md=view.render_markdown(a)
        self.assertNotIn("<img",md)
        self.assertNotIn("[click](javascript:",md)
        self.assertIn("&lt;img",md)

    @unittest.skipUnless(os.environ.get("PHARMA_SOURCE_EXPORT_REAL_PROJECTION"),"Optional explicitly supplied real FDA admission projection")
    def test_real_fda_saved_projection_source_bound_html_and_md(self):
        raw=json.loads(Path(os.environ["PHARMA_SOURCE_EXPORT_REAL_PROJECTION"]).read_text())
        projection=raw.get("regulatory_evidence",raw)
        a={"regulatory_evidence":projection}
        self.assertTrue(view._regulatory(a)[0]["valid"])
        html=view.render_html(a)
        md=view.render_markdown(a)
        self.assertTrue(projection["records"])
        for row in projection["records"]:
            self.assertIn(view._e(row["proper_name"]),html)
            self.assertIn(row["bla"],html)
            self.assertIn(row["original_approval_date"],html)
            self.assertIn(row["proof_sha256"],html)
            self.assertIn(row["proof_sha256"],md)
        self.assertIn("мировой охват не установлен",html)
        self.assertEqual(self.guard.call_count,0)


class OrdinaryExportHook(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        c=compiled()
        bundle=admitted(c)
        source=bundle["events"][0]
        record={"semantic_query":c,"question":"ENGINEERING ONLY","params":{
                "start":c["retrieval"]["start"],"end":c["retrieval"]["end"],
                "text":"Example disease","countries":["US"],"kinds":["molecule"]},
                "speed":"fast","items":[source]}
        q=decision_context.query(record,c["retrieval"]["end"])
        z=hub.identify([source],as_of=c["retrieval"]["end"],query=q)[0][0]
        scope=decision_context.project(q,z,[source],{})
        with patch.object(socket.socket,"connect",side_effect=AssertionError("Ordinary export fixture must be offline")):
            cls.card=hub.make(z,[source],{},c["retrieval"]["end"],
                             dict(deep=False,audit=False,reason="engineering offline"),
                             scope=scope,publication_evidence=bundle,adaptive=False)
        source_hash=cls.card["publication_evidence"]["accepted"][0]["snapshot_sha256"]
        cls.graph=dict(asset_id=cls.card["key"],as_of=c["retrieval"]["end"]+"T00:00:00+00:00",
                       revision=1,nodes=[dict(id="engineering-source",type="SourceSnapshot",version=1,
                           status="observed",label="Engineering public source",hash=source_hash,
                           url="https://pubmed.ncbi.nlm.nih.gov/900000001/",
                           data=dict(source="PubMed",locator="PubmedArticle/Article"))],edges=[])

    def test_actual_ordinary_html_calls_source_bound_renderer(self):
        with patch.object(view,"clinical_contract_for_export",wraps=view.clinical_contract_for_export) as check, \
             patch.object(view,"render_html",wraps=view.render_html) as render:
            html=decision_export.card(deepcopy(self.card))
        self.assertEqual(check.call_count,1)
        self.assertEqual(render.call_count,1)
        self.assertIn("clinical-effect-context",html)
        self.assertIn("К какому клиническому вопросу относятся результаты",html)
        self.assertIn("HR 0.62",html)
        self.assertIn("not_verified",html)
        self.assertIn("PMID 900000001",html)
        self.assertIn(view._e(self.card["unified_decision"]["recommendation"]["text"]),html)

    def test_actual_ordinary_html_does_not_render_tampered_publication_contract(self):
        a=deepcopy(self.card)
        a["publication_evidence"]["snapshots"][0]["raw_base64"]=base64.b64encode(xml().replace(b"0.62",b"0.22")).decode()
        with patch("clinical_intelligence_report.render",wraps=__import__("clinical_intelligence_report").render) as render:
            html=decision_export.card(a)
        render.assert_not_called()
        self.assertIn("Досье требует пересборки",html)
        self.assertNotIn("HR 0.62",html)
        self.assertNotIn("HR 0.22",html)
        self.assertIn("сохранённые числа не допущены",html)

    def test_graph_only_archive_unchanged_and_explicit_scoped_md_available(self):
        plain=dossier_export.render(self.graph["asset_id"],self.graph)
        self.assertEqual(set(plain),{"knowledge.csv","dossier.html","knowledge.json","sources.json"})
        self.assertNotIn(b"PMID 900000001",plain["dossier.html"])
        manifest,raw=dossier_export.build_archive(self.graph,decision_card=deepcopy(self.card))
        with ZipFile(BytesIO(raw)) as archive:
            md=archive.read("dossier.md").decode()
            html=archive.read("dossier.html").decode()
        self.assertIn("PMID 900000001",md)
        self.assertIn("HR 0.62",html)
        self.assertIn("dossier.md",manifest["members"])
        self.assertNotIn("raw_base64",md)
        self.assertNotIn("raw_base64",html)

    def test_optional_scientific_view_cannot_bypass_redacted_source_graph(self):
        graph=deepcopy(self.graph)
        graph["nodes"]=[]
        with self.assertRaisesRegex(ValueError,"absent or redacted"):
            dossier_export.render(graph["asset_id"],graph,decision_card=deepcopy(self.card))

    def test_optional_card_join_rejects_identity_cutoff_or_trace_mutation(self):
        for kind in ("identity","cutoff","trace"):
            a=deepcopy(self.card)
            if kind=="identity":
                a["key"]="other-asset"
            elif kind=="cutoff":
                a["evidence"]["as_of"]="2011-12-31"
            else:
                a["publication_evidence"]["accepted"][0]["pmid"]="900000002"
            with self.subTest(kind=kind),self.assertRaises(ValueError):
                dossier_export.render(self.graph["asset_id"],self.graph,decision_card=a)


if __name__=="__main__":
    unittest.main()
