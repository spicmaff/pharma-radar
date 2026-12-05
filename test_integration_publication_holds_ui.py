"""Read-only ordinary query publication holds: provenance, escaping and old archives."""
from pathlib import Path
import json,shutil,subprocess,unittest
ROOT=Path(__file__).parent
NODE=shutil.which("node")
SCRIPT="""const fs=require('fs'),vm=require('vm');
const input=JSON.parse(fs.readFileSync(0,'utf8'));
const context={window:{}};vm.createContext(context);
vm.runInContext(fs.readFileSync(input.path,'utf8'),context);
const before=JSON.stringify(input.query);
const html=context.window[input.function](input.query);
process.stdout.write(JSON.stringify({html,unchanged:before===JSON.stringify(input.query)}));"""
def render(query,function="radarPublicationHolds"):
    if not NODE:raise unittest.SkipTest("Node runtime is unavailable")
    run=subprocess.run([NODE,"-e",SCRIPT],input=json.dumps({"path":str(ROOT/"static/ask.js"),"query":query,"function":function}),
        capture_output=True,text=True,check=True)
    return json.loads(run.stdout)
def held():
    return {"state":"done","items":[],"question":"Исторический вопрос","publication_evidence":{"held":[{
        "pmid":"23724846","reason":"primary_uncorrected_trial_not_established",
        "blocking_related_notices":[{"reference_type":"ErratumIn","pmid":"31442371","source_ref":"N Engl J Med. 2018 Nov 29;379(22):2185."}]
    }]}}
class PublicationHoldViewTests(unittest.TestCase):
    def test_historical_correction_is_visible_without_clinical_conclusion(self):
        out=render(held());h=out["html"]
        for text in ("ожидающие проверки","23724846","31442371","версию первичного текста","на выбранную дату","не доказывает отсутствие эффекта"):
            self.assertIn(text,h)
        self.assertIn('href="https://pubmed.ncbi.nlm.nih.gov/31442371/"',h)
        self.assertTrue(out["unchanged"])
        self.assertNotIn("числа изменены",h)
        self.assertNotIn("числа не изменились",h)
        self.assertNotIn(" open",h)
    def test_source_reference_is_escaped(self):
        x=held();x["publication_evidence"]["held"][0]["blocking_related_notices"][0]["source_ref"]='<img src=x onerror="alert(1)"> & data'
        out=render(x);self.assertTrue(out["unchanged"])
        self.assertIn("&lt;img",out["html"]);self.assertNotIn("<img",out["html"])
        self.assertIn("&amp; data",out["html"])
    def test_untrusted_pmid_is_never_an_href(self):
        x=held();r=x["publication_evidence"]["held"][0]
        r["pmid"]='"><script>alert(1)</script>';r["url"]="javascript:alert(2)"
        r["blocking_related_notices"][0]["pmid"]="javascript:alert(3)"
        h=render(x)["html"];self.assertNotIn("<script>",h);self.assertNotIn('href="javascript:',h)
        self.assertNotIn('href="https://pubmed.ncbi.nlm.nih.gov/',h)
        self.assertIn("&lt;script&gt;",h)
    def test_unknown_reason_has_safe_human_fallback(self):
        x=held();r=x["publication_evidence"]["held"][0];r["reason"]="<svg onload=alert(1)>";r["blocking_related_notices"]=[]
        h=render(x)["html"];self.assertIn("проверка первичного текста не завершены",h);self.assertNotIn("<svg",h)
    def test_old_archive_without_envelope_is_unchanged(self):
        for x in ({},{"publication_evidence":None},{"publication_evidence":{"held":None}},{"publication_evidence":{"held":"wrong"}},{"publication_evidence":{"held":[None,4,[]]}}):
            out=render(x);self.assertEqual(out["html"],"");self.assertTrue(out["unchanged"])
    def test_display_bound_reports_remaining_records(self):
        x=held();x["publication_evidence"]["held"]=[{"pmid":str(100+i),"reason":"article_missing"} for i in range(10)]
        h=render(x)["html"];self.assertIn("10 записей",h);self.assertIn("полном JSON выпуска: 2",h)
        self.assertEqual(h.count('href="https://pubmed.ncbi.nlm.nih.gov/'),8)
    def test_notice_display_bound_is_explicit(self):
        x=held();x["publication_evidence"]["held"][0]["blocking_related_notices"]=[{"pmid":str(200+i)} for i in range(9)]
        h=render(x)["html"];self.assertIn("Ещё уведомлений в полной записи: 1",h)
    def test_empty_held_query_has_relevant_next_step(self):
        out=render(held(),"radarEmptyActions")
        self.assertIn("их результаты ожидают проверки",out["html"]);self.assertIn("Повторить исходный вопрос",out["html"])
        self.assertNotIn("за последний год",out["html"]);self.assertTrue(out["unchanged"])
    def test_empty_legacy_query_keeps_earlier_action(self):
        out=render({"state":"done","items":[],"question":"Example"},"radarEmptyActions")
        self.assertIn("за последний год",out["html"]);self.assertTrue(out["unchanged"])
    def test_run_details_in_both_query_and_card_view_includes_holds(self):
        out=render(held(),"radarRunDetails")
        self.assertIn("Как выполнен запрос",out["html"]);self.assertIn("Публикации, ожидающие проверки",out["html"])
        self.assertEqual(out["html"].count('class="qrun qpublicationholds"'),1);self.assertTrue(out["unchanged"])
    def test_empty_action_does_not_override_active_or_clarification(self):
        for change in ({"state":"search"},{"items":[{}]},{"clarify":True},{"profiles":[{}]}):
            x=held();x.update(change);self.assertEqual(render(x,"radarEmptyActions")["html"],"")
if __name__=="__main__":unittest.main()
