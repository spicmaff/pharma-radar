"""Engineering XML fixtures only; none are real medical evidence or benchmarks."""
import base64
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from xml.sax.saxutils import escape

import clinical_intelligence as ci
import clinical_statistics
import decision_context
import publication_evidence_runtime as p
import science_runtime
from biomedical_normalization.contract import digest
from semantic_predicates import verify_record_scope


def compiled(**updates):
    r = dict(start="2010-01-01", end="2012-12-31", products=["Examplemab"], conditions=["Example disease"],
             countries=["US", "EU"], market_countries=["RU"], mechanisms=[], classes=[], targets=[],
             modalities=[], phases=[], phase_combinations=[], identifiers=[], event_classes=["clinical", "regulatory"],
             date_field="updated", exclusions=[], require_results=False, clinical_qualifiers=[],
             regulatory_action="any", cell_origin="", compound_exclusions=[])
    r.update(updates)
    x = dict(schema="semantic-query/1", status="admitted", retrieval=r, constraints=[], inherited_constraints=[],
             analysis={}, question="ENGINEERING ONLY: Examplemab in Example disease, as of 2012.")
    x["interpretation_hash"] = digest(x)
    return x


def xml(pmid="900000001", *, title="Examplemab maintenance in Example disease",
        methods="Patients with Example disease received Examplemab or placebo in a randomized trial.",
        results="Progression-free survival was longer with Examplemab than placebo "
                "(hazard ratio for progression or death, 0.62; 95% confidence interval, 0.41 to 0.93).",
        year="2012", month="Jun", day="1", pubtype="Randomized Controlled Trial", extra="", abstracts=True):
    # Manufactured names and values are exclusively test transport input.
    abstract = ('<Abstract><AbstractText Label="METHODS">'+escape(methods)+'</AbstractText>'
                '<AbstractText Label="RESULTS">'+escape(results)+'</AbstractText></Abstract>') if abstracts else ""
    return ('<?xml version="1.0" encoding="UTF-8"?><PubmedArticleSet><PubmedArticle>'
            '<MedlineCitation><PMID>'+pmid+'</PMID><DateRevised><Year>2026</Year><Month>12</Month><Day>1</Day></DateRevised>'
            '<Article><Journal><JournalIssue><PubDate><Year>'+year+'</Year><Month>'+month+'</Month><Day>'+day+
            '</Day></PubDate></JournalIssue></Journal><ArticleTitle>'+escape(title)+'</ArticleTitle>'+abstract+
            '<PublicationTypeList><PublicationType>'+escape(pubtype)+'</PublicationType></PublicationTypeList></Article>'+
            extra+'</MedlineCitation><PubmedData><ArticleIdList><ArticleId IdType="pubmed">'+pmid+
            '</ArticleId></ArticleIdList></PubmedData></PubmedArticle></PubmedArticleSet>').encode()


def snap(body=None, ids=("900000001",)):
    return p.snapshot(body or xml(), ids, captured_at="2026-12-04T20:00:00+00:00")


def query(c=None, ids=("900000001",)):
    return {"id": "test-publication-query", "question": "ENGINEERING ONLY", "speed": "full",
            "semantic_query": c or compiled(), "items": [], "event_ledger": [],
            "retrieval_evidence": {"candidates": [
                {"record_type": "publication", "identifiers": {"pmid": [i]},
                 "candidate_id": "candidate:"+i, "identifier_conflicts": []} for i in ids]}}


def card(c=None):
    c = c or compiled()
    a = {"key": "engineering-example-asset", "name": "Examplemab", "kind": "molecule",
         "conditions": ["Example disease"], "clinical": [], "policy": {},
         "evidence": {"as_of": c["retrieval"]["end"], "asset": "engineering-example-asset", "claims": []},
         "research_scope": {"query": {"end": c["retrieval"]["end"], "semantic_query": c},
                            "cohort_status": {}}}
    a["clinical_intelligence"] = ci._finish(ci._base(a["key"], c["retrieval"]["end"]), a)
    return a


def admitted(c=None, body=None):
    c = c or compiled()
    snapshots = [snap(body)]
    out = p.extract_publications(snapshots, c)
    out["snapshots"] = snapshots
    return out


class PublicationAdmission(unittest.TestCase):
    def setUp(self):
        p._fetch.cache_clear()

    def test_literal_ratio_uses_original_bytes_locators_and_preserves_cohort(self):
        result = admitted()
        self.assertEqual(len(result["accepted"]), 1)
        source = result["accepted"][0]
        self.assertEqual(source["snapshot_sha256"], hashlib.sha256(xml()).hexdigest())
        self.assertEqual(source["record"]["countries"], [])
        self.assertEqual(source["record"]["event"], "publication")
        self.assertEqual(source["record"]["nct"], "")
        self.assertEqual(source["observations"][0]["value"]["estimate"], 0.62)
        self.assertIn("METHODS", xml().decode())
        self.assertIn("received Examplemab or placebo", source["population"]["source_abstract"])
        self.assertEqual(source["observations"][0]["value"]["orientation"], "not_verified")
        self.assertFalse(source["record"]["historical_snapshot"])
        self.assertEqual(source["record"]["source_version"], "2012-06-01")
        self.assertEqual(source["record"]["record_revision_date_bounds"], ["2026-12-01", "2026-12-01"])

    def test_source_digest_tamper_refused(self):
        source = snap()
        source["raw_base64"] = base64.b64encode(xml().replace(b"0.62", b"0.22")).decode()
        with self.assertRaisesRegex(ValueError, "hash"):
            p.extract_publications([source], compiled())

    def test_source_origin_and_bounds_refused(self):
        for key, value in [("source_url", "https://example.test/"), ("byte_length", p.MAX_BYTES+1),
                           ("historical_snapshot", True), ("captured_at", "2026-12-04T00:00:00")]:
            source = snap()
            source[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                p.extract_publications([source], compiled())

    def test_entity_payload_refused(self):
        body = b'<!DOCTYPE x [<!ENTITY x "forbidden">]>' + xml()
        with self.assertRaisesRegex(ValueError, "entities"):
            snap(body)

    def test_foreign_pmid_not_admitted(self):
        result = p.extract_publications([snap(xml(pmid="900000002"))], compiled())
        self.assertEqual(result["accepted"], [])
        self.assertIn("unrequested_or_invalid_pmid", [r["reason"] for r in result["held"]])

    def test_future_and_ambiguous_partial_dates_held(self):
        for body in [xml(year="2013"), xml(month="", day="")]:
            c = compiled(end="2012-06-30")
            result = p.extract_publications([snap(body)], c)
            self.assertEqual(result["accepted"], [])
            self.assertEqual(result["held"][0]["reason"], "publication_date_outside_or_ambiguous")

    def test_review_and_correction_are_not_primary_trial_effect(self):
        for body in [xml(pubtype="Review"), xml(extra="<CommentsCorrectionsList><CommentsCorrections RefType=\"ErratumIn\"/></CommentsCorrectionsList>")]:
            result = p.extract_publications([snap(body)], compiled())
            self.assertEqual(result["accepted"], [])
            self.assertEqual(result["held"][0]["reason"], "primary_uncorrected_trial_not_established")

    def test_exact_product_and_indication_required(self):
        for body in [xml(title="Othermab maintenance in Example disease"),
                     xml(title="Examplemab in unrelated disease", methods="Other condition", results="No results.")]:
            self.assertEqual(p.extract_publications([snap(body)], compiled())["accepted"], [])

    def test_unknown_or_ambiguous_ratio_abstains_without_denominators(self):
        for results in [
            "Examplemab versus placebo: hazard ratio 0.62; 95% CI 0.41 to 0.93.",
            "Progression-free survival for placebo was reported (hazard ratio 0.62; 95% CI 0.41 to 0.93).",
            "Progression-free survival with Examplemab versus placebo (hazard ratio 1.62; 95% CI 0.41 to 0.93).",
        ]:
            result = admitted(body=xml(results=results))
            self.assertEqual(len(result["accepted"]), 1)
            self.assertEqual(result["accepted"][0]["observations"], [])
            self.assertTrue(result["accepted"][0]["held_observations"])

    def test_absence_of_confidence_interval_does_not_invent_precision(self):
        result = admitted(body=xml(results="Examplemab versus placebo improved progression-free survival; hazard ratio 0.62."))
        self.assertEqual(result["accepted"][0]["observations"], [])

    def test_typed_clinical_qualifier_exact_positive_and_opposite(self):
        qualifier = {"kind": "sensitivity", "value": "platinum_sensitive", "polarity": "include",
                     "source": {"start": 0, "end": 18, "text": "platinum-sensitive"},
                     "source_question": "ENGINEERING ONLY"}
        c = compiled(clinical_qualifiers=[qualifier])
        absent = admitted(c)
        self.assertEqual(absent["accepted"], [])
        okay = admitted(c, xml(methods="Patients with platinum-sensitive Example disease received Examplemab or placebo."))
        self.assertEqual(len(okay["accepted"]), 1)
        conflict = admitted(c, xml(methods="Patients with platinum-sensitive or platinum-resistant Example disease received Examplemab or placebo."))
        self.assertEqual(conflict["accepted"], [])

    def test_explicit_country_unknown_is_held_without_affiliation_guess(self):
        c = compiled(countries=["US"])
        c["constraints"] = [{"kind": "country"}]
        result = admitted(c)
        self.assertEqual(result["accepted"], [])
        self.assertEqual(result["held"][0]["reason"], "explicit_scope_not_verified")

    def test_registry_results_posted_date_semantics_not_relabelled(self):
        result = admitted(compiled(date_field="result_posted"))
        self.assertEqual(result["accepted"], [])

    def test_explicit_nct_only_literal_source_link_is_admitted(self):
        c = compiled(identifiers=["NCT99999999"])
        self.assertEqual(admitted(c)["accepted"], [])
        yes = admitted(c, xml(methods="Patients received Examplemab or placebo. Trial registration: NCT99999999."))
        self.assertEqual(len(yes["accepted"]), 1)
        self.assertEqual(yes["events"][0]["nct"], "")
        self.assertEqual(yes["events"][0]["source_ncts"], ["NCT99999999"])

    def test_phase_not_inferred_from_rct_or_sample_size(self):
        self.assertEqual(admitted(compiled(phases=["PHASE3"]))["accepted"], [])
        yes = admitted(compiled(phases=["PHASE3"]), xml(pubtype="Clinical Trial, Phase III"))
        self.assertEqual(len(yes["accepted"]), 1)

    def test_generic_pmids_only_bounded_actual_ncbi_transport_hook(self):
        x = query(ids=tuple(str(900000001+i) for i in range(12)))
        x["retrieval_evidence"]["candidates"].append({"record_type": "publication",
                                                   "identifiers": {"doi": ["10.test/not-a-pmid"]}})
        with patch("quality_literature._ncbi", return_value=xml()) as transport:
            result = p.enrich_query_record(x, network=True)
        self.assertEqual(transport.call_count, 1)
        args, kwargs = transport.call_args
        self.assertEqual(args[0], "efetch")
        self.assertEqual(args[1]["db"], "pubmed")
        self.assertEqual(len(args[1]["id"].split(",")), p.MAX_PMIDS)
        self.assertLessEqual(kwargs["max_bytes"], p.MAX_BYTES)
        self.assertIn("deadline", kwargs)
        self.assertEqual(len(result["publication_evidence"]["acquisition"]["deferred_pmids"]), 4)
        self.assertEqual(result["items"][0]["event"], "publication")
        self.assertEqual(result["publication_evidence"]["acquisition"]["network_requests"], 1)
        self.assertEqual(x["items"], [])

    def test_bad_xml_reported_unavailable_and_original_query_preserved(self):
        x = query()
        with patch("quality_literature._ncbi", return_value=b"<broken>"):
            result = p.enrich_query_record(x, network=True)
        self.assertEqual(result["items"], [])
        self.assertEqual(result["publication_evidence"]["acquisition"]["status"], "unavailable")
        self.assertEqual(result["publication_evidence"]["acquisition"]["network_requests"], 1)
        self.assertEqual(len(result["publication_evidence"]["snapshots"]), 1)

    def test_network_failure_count_is_an_attempt_and_does_not_become_no_source(self):
        with patch("quality_literature._ncbi", side_effect=TimeoutError("test timeout")):
            result = p.enrich_query_record(query(), network=True)
        self.assertEqual(result["publication_evidence"]["acquisition"]["network_requests"], 1)
        self.assertEqual(result["publication_evidence"]["acquisition"]["status"], "unavailable")

    def test_offline_never_fetches(self):
        with patch("quality_literature._ncbi", side_effect=AssertionError("network forbidden")):
            result = p.enrich_query_record(query(), network=False)
        self.assertEqual(result["publication_evidence"]["acquisition"]["network_requests"], 0)
        self.assertEqual(result["publication_evidence"]["acquisition"]["status"], "blocked")

    def test_cache_retains_source_capture_time_and_is_scoped_by_data_root(self):
        with patch("quality_literature._ncbi", return_value=xml()) as transport, patch("publication_evidence_runtime.time.time", return_value=12345):
            with patch.dict(os.environ, {"RADAR_DATA": "/test-source-root-A"}):
                first = p.enrich_query_record(query(), network=True)
                cached = p.enrich_query_record(query(), network=True)
            with patch.dict(os.environ, {"RADAR_DATA": "/test-source-root-B"}):
                other = p.enrich_query_record(query(), network=True)
        self.assertEqual(transport.call_count, 2)
        self.assertTrue(cached["publication_evidence"]["acquisition"]["cache_hit"])
        self.assertFalse(other["publication_evidence"]["acquisition"]["cache_hit"])
        self.assertEqual(first["publication_evidence"]["snapshots"], cached["publication_evidence"]["snapshots"])

    def test_actual_pro5_math_and_replay_are_invoked_without_trial_denominator(self):
        evidence = admitted()
        with patch.object(clinical_statistics, "published_ratio", wraps=clinical_statistics.published_ratio) as calculation:
            a = p.attach_publications(card(), evidence, compiled())
            self.assertEqual(calculation.call_count, 1)
            verdict, cache = science_runtime.verify_clinical(a)
            self.assertTrue(verdict["valid"], verdict)
            self.assertGreaterEqual(calculation.call_count, 2)
        contract = a["clinical_intelligence"]
        self.assertEqual(len(contract["claims"]), 1)
        self.assertEqual(len(contract["calculations"]), 1)
        self.assertEqual(contract["claims"][0]["study"], "PMID:900000001")
        self.assertNotIn("total", contract["claims"][0]["value"])
        self.assertFalse(contract["decision_projection"]["candidate_benefit_established"])
        self.assertEqual(contract["calculations"][0]["status"], "calculated")
        self.assertEqual(a["clinical"], [])

    def test_claim_and_scope_tampering_fail_primary_replay(self):
        a = p.attach_publications(card(), admitted(), compiled())
        self.assertTrue(p.verify_attached(a)["valid"])
        bad = deepcopy(a)
        bad["clinical_intelligence"]["claims"][0]["value"]["estimate"] = 0.2
        self.assertFalse(p.verify_attached(bad)["valid"])
        other = deepcopy(a)
        other["research_scope"]["query"]["semantic_query"]["retrieval"]["conditions"] = ["Other disease"]
        self.assertFalse(p.verify_attached(other)["valid"])
        missing = deepcopy(a)
        missing.pop("publication_evidence")
        self.assertFalse(p.verify_attached(missing)["valid"])

    def test_attach_idempotent_and_does_not_recompute_old_observation(self):
        a = p.attach_publications(card(), admitted(), compiled())
        with patch.object(clinical_statistics, "published_ratio", wraps=clinical_statistics.published_ratio) as calculation:
            again = p.attach_publications(a, admitted(), compiled())
        self.assertEqual(calculation.call_count, 0)
        self.assertEqual(again["clinical_intelligence"]["claims"], a["clinical_intelligence"]["claims"])
        self.assertEqual(again["publication_evidence"]["receipt"]["new_claims"], 0)

    def test_other_product_never_receives_publication_effect(self):
        other = card()
        other["name"] = "Examplemab payload"
        result = p.attach_publications(other, admitted(), compiled())
        self.assertEqual(result["clinical_intelligence"]["claims"], [])
        self.assertNotIn("publication_evidence", result)

    def test_legacy_context_hook_respects_publication_default_country_and_explicit_scope(self):
        x = p.enrich_query_record(query(), acquire=lambda ids: xml())
        q = decision_context.query(x, "2012-12-31")
        self.assertEqual(decision_context.reason_outside(x["items"][0], q), "")
        q["semantic_query"]["constraints"] = [{"kind": "country"}]
        self.assertEqual(decision_context.reason_outside(x["items"][0], q), "publication_scope_unverified")

    def test_actual_normalization_calls_source_adapter_on_publication(self):
        import normalization_runtime
        x = p.enrich_query_record(query(), acquire=lambda ids: xml())
        q = decision_context.query(x, "2012-12-31")
        result = normalization_runtime.normalize_query_items(x["items"], "2012-12-31", q)
        self.assertEqual(result["normalization_manifest"]["input_events_sha256"], digest(x["items"]))
        self.assertEqual(len(result["groups"]), 1)
        self.assertEqual(result["groups"][0]["name"], "Examplemab")
        self.assertIsNone(result["groups"][0]["canonical_id"])
        self.assertTrue(result["bundle"]["receipt"]["normalization_service_executed"])
        public_sources = [s for s in result["bundle"]["sources"] if s.get("url", "").startswith("https://pubmed.")]
        self.assertTrue(public_sources)
        self.assertTrue(all(s["status"] == "verified" for s in public_sources))

    def test_primary_results_availability_is_not_registry_posting(self):
        yes = admitted(compiled(require_results=True))
        self.assertEqual(len(yes["accepted"]), 1)
        self.assertEqual(yes["events"][0]["event"], "publication")
        self.assertEqual(admitted(compiled(require_results=True, date_field="result_posted"))["accepted"], [])

    def test_explicit_country_exclusion_requires_known_geography(self):
        c = compiled(exclusions=[{"kind": "country", "value": "US"}])
        c["constraints"] = [{"kind": "country"}]
        self.assertEqual(admitted(c)["accepted"], [])

    def test_reported_ratios_in_background_are_not_current_trial_results(self):
        body = xml(results="No unambiguous reported ratio in this trial.")
        prior = ("Earlier trials of Examplemab versus placebo reported progression-free survival "
                 "(hazard ratio 0.62; 95% CI 0.41 to 0.93).")
        body = body.replace(b"<Abstract>", ("<Abstract><AbstractText Label=\"BACKGROUND\">"+prior+"</AbstractText>").encode(), 1)
        result = admitted(body=body)
        self.assertEqual(len(result["accepted"]), 1)
        self.assertEqual(result["accepted"][0]["observations"], [])

    def test_background_only_qualifier_is_not_the_trial_cohort(self):
        qualifier = {"kind": "sensitivity", "value": "platinum_sensitive", "polarity": "include",
                     "source": {"start": 0, "end": 18, "text": "platinum-sensitive"},
                     "source_question": "ENGINEERING ONLY"}
        body = xml().replace(b"<Abstract>", b"<Abstract><AbstractText Label=\"BACKGROUND\">Earlier trials in platinum-sensitive Example disease showed benefit.</AbstractText>", 1)
        result = admitted(compiled(clinical_qualifiers=[qualifier]), body)
        self.assertEqual(result["accepted"], [])

    def test_actual_compiler_historical_query_reaches_source_admission(self):
        from datetime import date
        from semantic_query import compile_query
        c = compile_query("Olaparib при раке яичников по состоянию на 31.12.2012", today=date(2026,12,4), use_model=False)
        self.assertEqual(c["status"], "admitted", c.get("unresolved"))
        # Explicitly manufactured transport XML for a plumbing test; not medical evidence.
        body = xml(title="Olaparib in ovarian cancer", methods="Patients with ovarian cancer received olaparib or placebo.",
                   results="Progression-free survival with olaparib versus placebo: hazard ratio 0.62; 95% CI 0.41 to 0.93.")
        with patch("quality_literature._ncbi", return_value=body) as transport:
            x = p.enrich_query_record(query(c), network=True)
        self.assertEqual(transport.call_count, 1)
        self.assertEqual(len(x["items"]), 1, x["publication_evidence"]["held"])
        self.assertEqual(x["items"][0]["event"], "publication")
        self.assertEqual(x["items"][0]["source_record_id"], "PMID:900000001")
        self.assertEqual(x["items"][0]["date"], "2012-06-01")
        self.assertEqual(x["publication_evidence"]["receipt"]["reported_ratio_observations"], 1)

    def test_common_bracketed_ci_label_is_literal_and_supported(self):
        body = xml(results="Progression-free survival with Examplemab versus placebo: hazard ratio 0.62; 95% confidence interval [CI], 0.41 to 0.93.")
        result = admitted(body=body)
        self.assertEqual(len(result["accepted"][0]["observations"]), 1)
        self.assertIn("[CI]", result["accepted"][0]["observations"][0]["extraction"]["quote"])

    def test_risk_reduction_or_percent_is_not_a_literal_risk_ratio(self):
        for measure in ["relative risk reduction 0.62; 95% CI 0.41 to 0.93", "relative risk 62%; 95% CI 41 to 93"]:
            body = xml(results="Progression-free survival with Examplemab versus placebo: "+measure+".")
            result = admitted(body=body)
            self.assertEqual(result["accepted"][0]["observations"], [])

    def test_explicit_subgroup_estimate_not_transferred_to_overall_cohort(self):
        body = xml(results="In a post-hoc subgroup, progression-free survival with Examplemab versus placebo: hazard ratio 0.62; 95% CI 0.41 to 0.93.")
        result = admitted(body=body)
        self.assertEqual(result["accepted"][0]["observations"], [])
        self.assertEqual(result["accepted"][0]["held_observations"][0]["reason"], "subgroup_estimand_mapping_not_established")

    def test_cell_product_not_relabelled_as_molecule(self):
        result = admitted(compiled(modalities=["cell"]))
        self.assertEqual(result["accepted"], [])
        self.assertEqual(result["held"][0]["reason"], "molecular_publication_adapter_not_cell_identity")


if __name__ == "__main__":
    unittest.main()
