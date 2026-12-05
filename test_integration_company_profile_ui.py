"""Company context is a collapsed, read-only view with no scientific authority."""
from copy import deepcopy
import unittest
from test_integration_publication_holds_ui import render

def query():
    return {"company_context":{"schema":"company-research-context/1","company":"Изварино Фарма",
        "status":"prepared","reviewed_on":"2026-12-04",
        "authority":{k:False for k in ("clinical_evidence","identity_equivalence","commercial_input","legal_rights",
                                     "manufacturing_readiness","changes_query_constraints","changes_decision")},
        "matched_areas":[{"id":"metabolism","title":"Метаболические заболевания","status":"marketed_portfolio",
                         "rationale":"Приоритет предложен аналитиком.","research_questions":["Проверить отдельные показания."]}],
        "sources":[{"id":"catalogue","title":"Каталог","url":"https://www.izvarino-pharma.ru/products/1","published_on":None}],
        "local_sources":{"results":[{"source_id":"catalogue","title":"Каталог","url":"https://www.izvarino-pharma.ru/products/1",
                                 "locator":"paragraph 1","text":"Сохранённый фрагмент источника."}]}}}
class CompanyViewTests(unittest.TestCase):
    def test_prepared_profile_sources_and_limits_are_read_only(self):
        out=render(query(),"radarCompanyDetails");h=out["html"]
        for t in ("Изварино Фарма","2026-12-04","Метаболические заболевания","Приоритет предложен аналитиком","не подтверждают клиническую эффективность","дата публикации не установлена","Сохранённый фрагмент"):
            self.assertIn(t,h)
        self.assertNotIn(" open",h);self.assertTrue(out["unchanged"])
        self.assertIn('href="https://www.izvarino-pharma.ru/products/1"',h)
    def test_untrusted_company_title_excerpt_and_url_are_escaped(self):
        x=query();c=x["company_context"];c["company"]="<img src=x>"
        c["matched_areas"][0]["title"]="<script>alert(1)</script>"
        c["local_sources"]["results"][0]["text"]="<svg onload=alert(1)>"
        c["sources"][0]["url"]="javascript:alert(2)"
        h=render(x,"radarCompanyDetails")["html"]
        self.assertNotIn("<img",h);self.assertNotIn("<script>",h);self.assertNotIn("<svg",h)
        self.assertNotIn('href="javascript:',h);self.assertIn("&lt;svg",h)
    def test_invalid_authority_hides_company_facts(self):
        x=query();x["company_context"]["authority"]["clinical_evidence"]=True
        h=render(x,"radarCompanyDetails")["html"]
        self.assertIn("требуется проверка",h);self.assertNotIn("Метаболические заболевания",h)
        self.assertNotIn("Сохранённый фрагмент",h)
    def test_historical_and_unresolved_states_do_not_show_new_company_facts(self):
        for state in ("profile_newer_than_query","waiting_for_interpretation","unavailable"):
            x=query();x["company_context"]["status"]=state
            h=render(x,"radarCompanyDetails")["html"]
            self.assertNotIn("Метаболические заболевания",h);self.assertNotIn("Сохранённый фрагмент",h)
            if state=="profile_newer_than_query":self.assertIn("не используются в этом историческом запросе",h)
    def test_missing_profile_leaves_old_view_unchanged(self):
        self.assertEqual(render({},"radarCompanyDetails")["html"],"")
    def test_run_details_contains_one_company_panel(self):
        h=render(query(),"radarRunDetails")["html"]
        self.assertEqual(h.count('class="qrun qcompanyprofile"'),1)

if __name__=="__main__":unittest.main()
