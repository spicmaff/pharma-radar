"""Offline compiler-to-retrieval identity-obligation boundaries; no alias proof."""
import copy
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import integration_research as bridge
import semantic_query as sq
from retrieval_coverage.models import Page

QUESTION = ("На 31.07.2013 найдите и идентифицируйте lambrolizumab/MK-3475, подготовьте досье раннего anti-PD-1 при распространённой меланоме. "
            "Отделите частоту ответа, его длительность, предшествующий ipilimumab и отсутствующее сравнение выживаемости.")


class EmptyRecordedSource:
    """Explicit test double. No records, no claims, no network."""
    version = "TEST_DOUBLE_EMPTY_IDENTITY_SCOPE_1"
    def __init__(self):
        self.calls = []
    def search(self, query, cursor=None):
        self.calls.append((copy.deepcopy(query.to_dict()), cursor))
        return Page([], total=0, exhausted=True)


class IdentityObligationBoundary(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.network = patch.object(socket.socket, "connect",
                                    side_effect=AssertionError("External network forbidden"))
        self.network.start()
        self.addCleanup(self.network.stop)
        self.addCleanup(self.temp.cleanup)

    def compiled(self):
        c = sq.compile_query(QUESTION, today="2026-12-04", use_model=False)
        self.assertEqual(c["status"], "admitted", c.get("unresolved_constraints"))
        self.assertTrue(sq.validate(c)["valid"], sq.validate(c))
        return c

    def record(self, c=None):
        c = c or self.compiled()
        return dict(id="1" * 32, speed="fast", question=c["question"], semantic_query=c)

    def identity(self, c):
        return next(v for v in c["analysis"]["obligations"] if v["kind"] == "identity")

    def denied(self, c):
        adapter = EmptyRecordedSource()
        result = bridge.enrich_query(self.record(c), directory=self.root,
                                     adapters={"pubmed": adapter}, network=False)
        self.assertEqual(result["integration_research"]["status"], "blocked_scope")
        self.assertEqual(adapter.calls, [])
        self.assertEqual(result["integration_research"]["model_calls"], 0)
        self.assertEqual(result["integration_research"]["network_requests"], 0)
        self.assertNotIn("retrieval_evidence", result)

    def test_original_multigoal_dossier_preserves_every_constraint_and_role(self):
        c = self.compiled()
        before = copy.deepcopy(c)
        actual = bridge._public_spec(self.record(c))
        self.assertEqual(actual, c["retrieval"])
        self.assertEqual(c, before)
        self.assertEqual(c["analysis"]["intent"], "dossier")
        self.assertEqual(actual["product_logic"], "any")
        self.assertEqual(actual["products"], ["lambrolizumab", "MK-3475"])
        self.assertEqual(actual["conditions"], ["Melanoma"])
        self.assertEqual(actual["mechanisms"], ["PD-1 inhibition"])
        self.assertEqual((actual["start"], actual["end"]), ("1900-01-01", "2013-07-31"))
        self.assertEqual(actual["countries"], ["US", "JP", "CN"])
        self.assertEqual(actual["market_countries"], ["RU"])
        self.assertEqual(actual["clinical_qualifiers"][0]["value"], "advanced")
        roles = {r["canonical"]: r["role"] for r in c["analysis"]["asset_roles"]}
        self.assertEqual(roles["ipilimumab"], "prior_therapy")
        self.assertEqual(roles["lambrolizumab"], "primary")
        self.assertNotIn("ipilimumab", actual["products"])
        self.assertEqual({o["kind"] for o in c["analysis"]["obligations"]},
                         {"identity", "endpoints", "evidence_gaps", "requested_analysis"})
        self.assertIs(c["provenance"]["identity_decision"], False)
        self.assertEqual(c["model_usage"]["qwen"]["calls"], 0)
        self.assertEqual(c["model_usage"]["e5"]["calls"], 0)

    def test_actual_bridge_invokes_empty_source_and_preserves_cutoff_without_claims(self):
        record = self.record()
        before = copy.deepcopy(record)
        adapter = EmptyRecordedSource()
        result = bridge.enrich_query(record, directory=self.root,
                                     adapters={"pubmed": adapter}, network=False)
        self.assertNotEqual(result["integration_research"]["status"], "blocked_scope")
        self.assertEqual(len(adapter.calls), 1)
        query = adapter.calls[0][0]
        self.assertEqual(query["options"]["original_controlled_text"], record["semantic_query"]["retrieval"]["text"])
        self.assertEqual(query["options"]["semantic_scope"], record["semantic_query"]["retrieval"])
        self.assertEqual(query["date_field"], "published")
        self.assertEqual((query["since"], query["until"]), ("1900-01-01", "2013-07-31"))
        self.assertEqual(result["semantic_query"], record["semantic_query"])
        self.assertEqual(result["retrieval_evidence"]["candidates"], [])
        self.assertEqual(result["integration_research"]["network_requests"], 0)
        self.assertEqual(result["integration_research"]["model_calls"], 0)
        self.assertEqual(record, before)

    def test_existing_unverified_alternative_names_remain_distinct(self):
        c = sq.compile_query("Разбери LN-144/lifileucel при меланоме.",
                             today="2026-12-04", use_model=False)
        self.assertEqual(c["status"], "admitted")
        self.assertEqual(bridge._public_spec(self.record(c)), c["retrieval"])
        self.assertEqual(len(c["retrieval"]["products"]), 2)
        self.assertIs(c["provenance"]["identity_decision"], False)

    def test_missing_identity_obligation_blocks_even_with_model_proposal(self):
        c = self.compiled()
        c["analysis"]["obligations"] = [v for v in c["analysis"]["obligations"] if v["kind"] != "identity"]
        c["model_proposals"] = [{"relation": "same_asset", "accepted": False,
                                 "names": ["lambrolizumab", "MK-3475"]}]
        self.denied(c)

    def test_unrelated_unqualified_product_list_stays_blocked(self):
        c = sq.compile_query("Найди pembrolizumab и nivolumab при melanoma.",
                             today="2026-12-04", use_model=False)
        self.assertEqual(c["status"], "needs_clarification")
        self.denied(c)

    def test_only_one_subject_covered_does_not_authorize_other_name(self):
        c = self.compiled()
        role = next(r for r in c["analysis"]["asset_roles"] if r["canonical"] == "lambrolizumab")
        self.identity(c).update(source=copy.deepcopy(role["source"]), text=role["source"]["text"])
        self.denied(c)

    def test_forged_source_question_and_literal_span_block(self):
        for mutate in [
            lambda c: self.identity(c).update(source_question=QUESTION + " outside"),
            lambda c: self.identity(c)["source"].update(text="lambrolizumab and something else"),
            lambda c: self.identity(c)["source"].update(start=True),
            lambda c: self.identity(c).update(text="same asset proven"),
        ]:
            with self.subTest(mutate=mutate):
                c = self.compiled(); mutate(c); self.denied(c)

    def test_role_source_and_canonical_must_match_literal_product_constraint(self):
        for mutate in [
            lambda c: c["constraints"].__setitem__(slice(None), [x for x in c["constraints"] if x.get("value") != "MK-3475"]),
            lambda c: next(r for r in c["analysis"]["asset_roles"] if r["canonical"] == "MK-3475").update(canonical="nivolumab"),
            lambda c: next(r for r in c["analysis"]["asset_roles"] if r["canonical"] == "MK-3475").update(role="prior_therapy"),
        ]:
            with self.subTest(mutate=mutate):
                c = self.compiled(); mutate(c); self.denied(c)

    def test_prior_therapy_or_additional_product_cannot_expand_or_scope(self):
        for name in ["ipilimumab", "nivolumab"]:
            with self.subTest(name=name):
                c = self.compiled()
                c["retrieval"]["products"].append(name)
                self.denied(c)

    def test_global_text_and_unresolved_constraints_still_block(self):
        for text in ["*", "all drugs", "все препараты"]:
            with self.subTest(text=text):
                c = self.compiled(); c["retrieval"]["text"] = text; self.denied(c)
        c = self.compiled()
        c["unresolved_constraints"] = [{"reason": "unmapped scientific constraint"}]
        self.denied(c)

    def test_followup_inherits_identity_anchors_but_not_geography(self):
        parent = self.compiled()
        child = sq.compile_query("Только в США.", previous=parent, use_model=False)
        self.assertEqual(child["status"], "admitted")
        self.assertTrue(sq.validate(child)["valid"], sq.validate(child))
        spec = bridge._public_spec(self.record(child))
        self.assertEqual(spec["countries"], ["US"])
        self.assertEqual(spec["products"], parent["retrieval"]["products"])
        self.assertEqual(spec["end"], "2013-07-31")
        self.assertEqual(child["analysis"]["asset_roles"], parent["analysis"]["asset_roles"])
        self.assertEqual(child["analysis"]["obligations"], parent["analysis"]["obligations"])
        self.assertEqual(child["analysis"]["intent"], "dossier")

    def test_inheritance_without_parent_binding_cannot_authorize(self):
        child = sq.compile_query("Только в США.", previous=self.compiled(), use_model=False)
        for row in child["inherited_constraints"]:
            row["parent_hash"] = "unverified"
        self.denied(child)

    def test_existing_explicit_comparison_contract_still_works(self):
        c = sq.compile_query("Сравните pembrolizumab и nivolumab при melanoma.",
                             today="2026-12-04", use_model=False)
        self.assertEqual(c["status"], "admitted")
        self.assertEqual(c["analysis"]["intent"], "comparison")
        self.assertEqual(bridge._public_spec(self.record(c)), c["retrieval"])


    def test_projection_receipt_persists_even_when_source_has_no_results(self):
        import json
        record = self.record()
        adapter = EmptyRecordedSource()
        result = bridge.enrich_query(record, directory=self.root, adapters={"pubmed": adapter}, network=False)
        projections = result["integration_research"]["source_query_projections"]
        self.assertEqual(len(projections), 1)
        p = projections[0]
        self.assertEqual(p["provider_text"],
            '("lambrolizumab"[Title/Abstract] OR "MK-3475"[Title/Abstract]) AND ("Melanoma"[Title/Abstract])')
        self.assertEqual(p["provider_search_parameters"]["maxdate"], "2013/07/31")
        self.assertEqual(p["deferred_to_admission"]["mechanisms"], ["PD-1 inhibition"])
        self.assertEqual(p["deferred_to_admission"]["clinical_qualifiers"],
                         record["semantic_query"]["retrieval"]["clinical_qualifiers"])
        self.assertTrue(p["all_source_predicates_still_mandatory"])
        self.assertIs(p["identity_proven"], False)
        self.assertEqual(p["http_receipts"], [])
        report = json.loads(Path(result["integration_research"]["report_path"]).read_text())
        self.assertEqual(report["source_query_projections"], projections)
        repeated = bridge.enrich_query(record, directory=self.root, adapters={"pubmed": adapter}, network=False)
        self.assertTrue(repeated["integration_research"]["cache_hit"])
        self.assertEqual(len(adapter.calls), 1)
        self.assertEqual(repeated["integration_research"]["source_query_projections"], projections)

    def test_projection_actual_native_adapter_parameters_and_http_receipt(self):
        import io
        import json
        from urllib.parse import urlparse, parse_qs
        from retrieval_coverage.__main__ import adapters
        from retrieval_coverage.transport import HttpTransport
        class Response(io.BytesIO):
            status = 200
            headers = {"Content-Type": "application/json"}
        requests = []
        def opener(request, timeout=None):
            requests.append(request.full_url)
            payload = ({"esearchresult": {"count": "0", "idlist": []}}
                       if "ncbi.nlm.nih.gov" in request.full_url else
                       {"hitCount": 0, "resultList": {"result": []}})
            return Response(json.dumps(payload).encode())
        transport = HttpTransport(self.root/"transport", opener=opener, retries=0)
        all_adapters = adapters(transport)
        result = bridge.enrich_query(self.record(), directory=self.root, transport=transport,
            adapters={name: all_adapters[name] for name in ("pubmed", "europe_pmc")}, network=False)
        self.assertEqual(len(requests), 2)
        projections = result["integration_research"]["source_query_projections"]
        self.assertEqual(len(projections), 2)
        for row in projections:
            actual = next(url for url in requests if url == row["http_receipts"][0]["url"])
            params = parse_qs(urlparse(actual).query)
            for key, value in row["provider_search_parameters"].items():
                self.assertEqual(params[key], [value])
            self.assertNotIn("pembrolizumab", actual.casefold())
            self.assertNotIn("inhibition", params.get("term", params.get("query"))[0])
            self.assertEqual(row["original_constraints"], self.compiled()["retrieval"])
        epmc = next(r for r in projections if r["source"] == "europe_pmc")
        self.assertIn('TITLE_ABS:"MK-3475"', epmc["provider_search_parameters"]["query"])
        self.assertTrue(epmc["provider_search_parameters"]["query"].endswith(
            "FIRST_PDATE:[1900-01-01 TO 2013-07-31]"))

    def test_projection_never_overrides_an_explicit_update_date(self):
        c = self.compiled()
        c["retrieval"].update(date_field="last_update", date_field_explicit=True)
        adapter = EmptyRecordedSource()
        out = bridge.enrich_query(self.record(c), directory=self.root,
                                 adapters={"pubmed": adapter}, network=False)
        self.assertEqual(adapter.calls[0][0]["date_field"], "updated")
        projection = out["integration_research"]["source_query_projections"][0]
        self.assertEqual(projection["provider_search_parameters"]["datetype"], "mdat")
        self.assertEqual(projection["provider_search_parameters"]["maxdate"], "2013/07/31")

    def test_projection_never_replaces_exact_identifiers_with_product_search(self):
        c = self.compiled()
        c["retrieval"]["identifiers"] = ["NCT01081951"]
        adapter = EmptyRecordedSource()
        out = bridge.enrich_query(self.record(c), directory=self.root,
                                 adapters={"pubmed": adapter}, network=False)
        self.assertEqual(adapter.calls[0][0]["text"], '"NCT01081951"')
        self.assertEqual(adapter.calls[0][0]["identifiers"], ["NCT01081951"])
        self.assertEqual(out["integration_research"]["source_query_projections"], [])

    def test_projection_does_not_apply_to_comparison_without_identity_obligation(self):
        c = sq.compile_query("Сравните pembrolizumab и nivolumab при melanoma.",
                             today="2026-12-04", use_model=False)
        adapter = EmptyRecordedSource()
        out = bridge.enrich_query(self.record(c), directory=self.root,
                                 adapters={"pubmed": adapter}, network=False)
        self.assertEqual(adapter.calls[0][0]["text"], c["retrieval"]["text"])
        self.assertEqual(out["integration_research"]["source_query_projections"], [])

    def test_provider_syntax_inside_literal_subject_fails_before_network(self):
        def replace_all(value):
            if isinstance(value, str): return value.replace("MK-3475", "MK-34*5")
            if isinstance(value, list): return [replace_all(v) for v in value]
            if isinstance(value, dict): return {k: replace_all(v) for k, v in value.items()}
            return value
        c = replace_all(self.compiled())
        self.assertTrue(bridge._identity_obligation_allows_disjunction(c, c["retrieval"]))
        self.denied(c)

    def test_projection_scope_mismatch_cannot_be_forwarded(self):
        from retrieval_coverage.models import Query
        c = self.compiled()
        scope = c["retrieval"]
        identity = bridge._identity_discovery_scope(c, scope)
        adapter = EmptyRecordedSource()
        wrapped = bridge.LiteratureDateAdapter("pubmed", adapter, scope, identity=identity)
        query = Query(scope["text"], since=scope["start"], until=scope["end"], date_field="published",
                      options={"semantic_scope": dict(scope, countries=[])})
        with self.assertRaises(ValueError):
            wrapped.search(query)
        self.assertEqual(adapter.calls, [])

    def test_actual_scope_gate_does_not_admit_deferred_predicates_from_search_text(self):
        from semantic_predicates import verify_record_scope
        c = self.compiled()
        r = dict(name="lambrolizumab", product_names=["lambrolizumab"], event="publication",
                 date="2013-06-02", nct="", countries=["US"], source_publication_date="2013-06-02",
                 source_has_results=True, phase="PHASE1",
                 source_title="Lambrolizumab in melanoma", source_abstract="Patients received lambrolizumab.",
                 source_abstract_sections=[dict(label="METHODS", nlm_category="METHODS",
                                                text="Patients with melanoma received lambrolizumab.")])
        verdict = verify_record_scope(r, c)
        self.assertFalse(verdict["passed"])
        self.assertIs(verdict["identity_assertion"], False)
        checks = {row["kind"]: row for row in verdict["checks"]}
        self.assertFalse(checks["mechanism"]["passed"])
        self.assertFalse(checks["disease_stage"]["passed"])


    def test_equal_public_scope_with_different_identity_plan_has_separate_cache(self):
        identity = sq.compile_query("Разбери lambrolizumab/MK-3475 при меланоме.",
                                    today="2026-12-04", use_model=False)
        comparison = sq.compile_query("Сравните lambrolizumab и MK-3475 при меланоме.",
                                      today="2026-12-04", use_model=False)
        self.assertEqual(identity["status"], "admitted")
        self.assertEqual(comparison["status"], "admitted")
        self.assertEqual(identity["retrieval"], comparison["retrieval"])
        first, second = EmptyRecordedSource(), EmptyRecordedSource()
        a = bridge.enrich_query(self.record(identity), directory=self.root,
                               adapters={"pubmed": first}, network=False)
        b = bridge.enrich_query(self.record(comparison), directory=self.root,
                               adapters={"pubmed": second}, network=False)
        self.assertFalse(a["integration_research"]["cache_hit"])
        self.assertFalse(b["integration_research"]["cache_hit"])
        self.assertEqual(len(first.calls), 1)
        self.assertEqual(len(second.calls), 1)
        self.assertNotEqual(a["integration_research"]["report_path"], b["integration_research"]["report_path"])
        self.assertNotEqual(first.calls[0][0]["text"], second.calls[0][0]["text"])
        self.assertEqual(second.calls[0][0]["text"], comparison["retrieval"]["text"])
        self.assertEqual(b["integration_research"]["source_query_projections"], [])


if __name__ == "__main__":
    unittest.main()
