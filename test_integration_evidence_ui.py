"""UI evidence projection: source labels, unknowns, escaping and read-only input."""
from pathlib import Path
import copy,json,shutil,subprocess,unittest
ROOT=Path(__file__).parent
NODE=shutil.which("node")
SCRIPT="""const fs=require('fs'),vm=require('vm');
const input=JSON.parse(fs.readFileSync(0,'utf8'));
const context={window:{}};vm.createContext(context);
vm.runInContext(fs.readFileSync(input.path,'utf8'),context);
const before=JSON.stringify(input.card),html=context.window.radarResearch.sourceEvidence(input.card);
process.stdout.write(JSON.stringify({html,unchanged:before===JSON.stringify(input.card)}));"""
def render(card):
    if not NODE:raise unittest.SkipTest("Node runtime is unavailable")
    run=subprocess.run([NODE,"-e",SCRIPT],input=json.dumps({"path":str(ROOT/"static/research_tools.js"),"card":card}),
        capture_output=True,text=True,check=True)
    return json.loads(run.stdout)
def example():
    return {"clinical_intelligence":{"evidence_validation":{"valid":True},"claims":[{
       "kind":"contrast","study":"PMID:1","value":{"measure":"HR","endpoint":"PFS","estimate":0.65,"ci_low":0.5,"ci_high":0.85,"ci_pct":95},
       "source":{"source_type":"primary_publication","pmid":"1","url":"https://pubmed.ncbi.nlm.nih.gov/1/","date":"2012-01-01","locator":"Abstract/RESULTS"}}],
       "calculations":[{"status":"calculated"},{"status":"abstained"}]},
       "unified_decision":{"clinical":{"contract_valid":True},"economics":{"npv_rub":None},"forecast":{"validated":False},
                           "value_of_information":{"evpi_rub":None},"research_tasks":[]},
       "publication_evidence":{"receipt":{"accepted_articles":1}}}
class EvidenceViewTests(unittest.TestCase):
    def test_source_ratio_keeps_uncertainty_and_unknowns(self):
        out=render(example());html=out["html"]
        for text in ("PMID 1","PFS","2012-01-01","Направление сравнения","NPV не определена","не подтверждён независимой проверкой"):
            self.assertIn(text,html)
        self.assertIn('href="https://pubmed.ncbi.nlm.nih.gov/1/"',html)
        self.assertTrue(out["unchanged"])
        self.assertNotIn("0 ₽ NPV",html)
    def test_invalid_contract_holds_source_numbers(self):
        a=example();a["unified_decision"]["clinical"]["contract_valid"]=False
        html=render(a)["html"]
        self.assertNotIn("Опубликованная оценка",html)
        self.assertNotIn("PMID 1",html)
        self.assertIn("требует проверки",html)
    def test_untrusted_text_and_links_are_escaped(self):
        a=example();a["clinical_intelligence"]["claims"][0]["source"]["url"]="javascript:alert(1)"
        a["clinical_intelligence"]["claims"][0]["value"]["endpoint"]='<img src=x onerror="alert(1)">'
        a["research_scope"]={"query":{"semantic_query":{"analysis":{"obligations":[{"text":"<script>alert(2)</script>"}]}}}}
        html=render(a)["html"]
        self.assertNotIn("<img",html);self.assertNotIn("<script>",html)
        self.assertNotIn('href="javascript:',html)
        self.assertIn("&lt;img",html);self.assertIn("&lt;script&gt;",html)
    def test_regulatory_source_is_not_effect_or_rights(self):
        a={"regulatory_evidence":{"records":[{"proper_name":"Example autologous T cells","brand":"Example","bla":"000000",
           "original_approval_date":"2020-01-01","original_indication":{"text":"<b>Quoted indication</b>","evidence":[{
               "source_url":"https://www.fda.gov/example.pdf","source_locator":"p. 1"}]},
           "associated_ncts":[{"nct":"NCT00000000","clinical_effect_attribution":False}]}],"held":[]}}
        html=render(a)["html"]
        for value in ("BLA 000000","2020-01-01","Оригинал решения","не подтверждает величину эффекта","права на территории РФ"):
            self.assertIn(value,html)
        self.assertIn("&lt;b&gt;Quoted indication&lt;/b&gt;",html)
        self.assertNotIn("<b>Quoted indication</b>",html)
if __name__=="__main__":unittest.main()
