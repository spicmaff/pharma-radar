import unittest
from types import SimpleNamespace
from unittest.mock import Mock
from integration_research import RegulatoryContextAdapter
from regulatory_admission import append_regulatory_summary
from retrieval_coverage.fda_events import catalogue_names
from retrieval_coverage.models import Query


class NamedRegulatoryHistory(unittest.TestCase):
    def test_short_catalogue_development_annotation(self):
        self.assertEqual(catalogue_names("Trade (compound alpha [c-alpha])"),("Trade","compound alpha"))
        self.assertEqual(catalogue_names("Trade (compound alpha [and compound beta])"),("Trade","compound alpha [and compound beta]"))
        self.assertEqual(catalogue_names("Trade (compound plus second)"),("Trade","compound plus second"))

    def test_projection_is_source_and_product_bounded(self):
        for name,products,events,field,expected in [
            ("fda_cber",["Drug"],["regulatory"],"approved","initial_approval"),
            ("ema",["Drug"],["regulatory"],"approved","any"),
            ("fda_cber",[],["regulatory"],"approved","any"),
            ("fda_cber",["A","B"],["regulatory"],"approved","any"),
            ("fda_cber",["Drug"],["regulatory","protocol"],"approved","any"),
            ("fda_cber",["Drug"],["regulatory"],"updated","any"),
        ]:
            scope=dict(products=products,event_classes=events,regulatory_action="any")
            inner=Mock()
            inner.search.return_value=SimpleNamespace(warnings=[],records=[])
            query=Query("Drug",date_field=field,countries=["United States"],options={"semantic_scope":scope})
            RegulatoryContextAdapter(name,inner,scope).search(query)
            native=inner.search.call_args.args[0]
            self.assertEqual(native.options["semantic_scope"]["regulatory_action"],expected)
            self.assertEqual(query.options["semantic_scope"]["regulatory_action"],"any")
            self.assertEqual(query.countries,["United States"])

    def test_unconfirmed_source_not_negative_and_territorial_gate(self):
        rec=dict(state="done",question="Патенты в России и готовность к локальному производству?",
                 regulatory_retrieval_admission={"held":[]},items=[],summary="",
                 semantic_query={"retrieval":{"countries":["US"],"products":["A"],"market_countries":["RU"],
                                             "event_classes":["regulatory"]}},
                 integration_research={"coverage":[{"source":"fda_cber","errors":[{"category":"offline_miss"}]}]})
        append_regulatory_summary(rec)
        self.assertIn("offline_miss",rec["summary"])
        self.assertEqual(set(rec["territorial_assessment"]["gaps"]),{"patent_rights","manufacturing"})
        first=rec["summary"]
        append_regulatory_summary(rec)
        self.assertEqual(first,rec["summary"])
        rec.pop("territorial_assessment")
        rec["question"]="Был ли препарат одобрен?"
        append_regulatory_summary(rec)
        self.assertNotIn("territorial_assessment",rec)
