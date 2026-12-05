"""Offline release replay of captured public CT.gov responses through dossier persistence.

Registry bytes are real, losslessly compressed and hash-checked. Query envelopes
and deliberately corrupted controls are test scaffolding. Non-registry adapters
are replaced by explicit unavailable/empty responses; they are not clinical facts.
"""
from contextlib import ExitStack
from copy import deepcopy
import gzip
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import uuid

import decision_clinic
import decision_depth
import decision_econ
import decision_export
import decision_hub as hub
import decision_quantitative
import query_engine
import store

CUTOFF = "2026-12-04"
FIXTURES = Path(__file__).with_name("fixtures") / "release_quantitative_v56"
MANIFEST = {row["nct"]: row for row in json.loads((FIXTURES / "manifest.json").read_text())}


def raw_record(nct):
    row = MANIFEST[nct]
    raw = gzip.decompress((FIXTURES / row["file"]).read_bytes())
    if sha256(raw).hexdigest() != row["sha256"] or len(raw) != row["bytes"]:
        raise AssertionError("Public registry fixture does not match its provenance manifest.")
    data = json.loads(raw)
    if data["protocolSection"]["identificationModule"]["nctId"] != nct:
        raise AssertionError("Fixture identity mismatch.")
    return data


def parsed_record(nct, data=None, cutoff=CUTOFF):
    raw = raw_record(nct) if data is None else data
    study = decision_clinic._parse(raw, nct, cutoff)
    # Mutated controls receive their own hash and never claim the captured bytes.
    digest = MANIFEST[nct]["sha256"] if data is None else sha256(
        json.dumps(raw, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return dict(study, source_sha256=digest)


def empty_literature(*args, **kwargs):
    return dict(status="empty", text="Offline replay: literature is outside this test.",
                review="No publication claim is supplied.", metrics={}, sources=[], papers=[])


def empty_industry(*args, **kwargs):
    return {key: dict(status="unavailable", text="Offline replay: no industry claim.",
                     review="Outside this replay.", metrics={}, sources=[])
            for key in ("regulatory", "rights", "production", "competition")}


def no_followup(papers, *args, **kwargs):
    return dict(papers, deepening=dict(status="skipped", reason="offline_release_replay",
                requests=0, cache_hits=0, new_refs=0))


class ReleaseQuantitativeReplay(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(prefix="radar-v56-quantitative-")
        self.addCleanup(folder.cleanup)
        self.data = Path(folder.name)
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        for obj, key, value in ((store, "DATA", self.data),
                                (hub, "ROOT", self.data / "decisions-v5")):
            self.stack.enter_context(patch.object(obj, key, value))
        self.stack.enter_context(patch("decision_papers.analyze", side_effect=empty_literature))
        self.stack.enter_context(patch("decision_industry.analyze", side_effect=empty_industry))
        self.stack.enter_context(patch("decision_lit_search.deepen", side_effect=no_followup))
        self.stack.enter_context(patch("decision_depth._model",
            side_effect=lambda plan, choices, budget, card: choices[0]))
        self.stack.enter_context(patch("decision_eu_registry.assess", return_value=dict(
            status="unavailable", text="Offline replay: EMA outside this test.",
            review="No regulatory claim is supplied.", metrics={}, records=[], sources=[])))
        self.network = self.stack.enter_context(patch("urllib.request.urlopen",
            side_effect=AssertionError("Offline replay attempted network I/O.")))

    def replay(self, nct, name, mode="full", study=None, kind="molecule"):
        current = parsed_record(nct) if study is None else deepcopy(study)
        raw = raw_record(nct)["protocolSection"]
        conditions = raw.get("conditionsModule", {}).get("conditions", [])
        # One synthetic query envelope describes the captured registry item.
        event = dict(event_id="release-replay-" + nct, event="trial_update",
                     nct=nct, name=name, interventions=[name], kind=kind,
                     date=current.get("updated") or MANIFEST[nct]["updated"],
                     conditions=conditions, source_conditions=conditions,
                     title=raw["identificationModule"]["briefTitle"], phase=current.get("phase"),
                     countries=[], source="ClinicalTrials.gov", geo_role="study_site",
                     url="https://clinicaltrials.gov/study/" + nct,
                     status=current.get("status"), source_version=current.get("updated"))
        run_id = uuid.uuid4().hex
        question = dict(id=run_id, question="Offline public-registry replay: " + name,
                        speed=mode, state="done", created=CUTOFF + "T12:00:00Z",
                        params=dict(start="2000-01-01", end=CUTOFF, text="",
                                    countries=[], kinds=["molecule", "cell"]),
                        items=[event])
        query_engine.save(question)
        with patch.object(hub, "getstudy", return_value=current):
            hub.dispatch("status", dict(id=run_id))
            hub.JOBS[run_id].result(timeout=40)
        report = hub.dispatch("report", dict(id=run_id))
        self.assertEqual(report["status"]["state"], "done")
        self.assertEqual(report["status"]["done"], 1)
        card, = report["cards"]
        self.assertEqual(card["ncts"], [nct])
        self.assertEqual(card["name"].casefold(), name.casefold())
        self.network.assert_not_called()
        return run_id, card, report

    def test_olympia_registry_to_saved_dossier_trace_and_html(self):
        run_id, card, report = self.replay("NCT02032823", "Olaparib")
        q = card["quantitative_analysis"]
        clinical = q["clinical"]
        self.assertEqual([(r["arm"], r["affected"], r["at_risk"]) for r in clinical["risks"]],
                         [("Olaparib", 79, 911), ("Placebo", 79, 904)])
        effect, = clinical["reported_effects"]
        self.assertEqual((effect["value"]["estimate"], effect["value"]["ci_low"],
                          effect["value"]["ci_high"], effect["value"]["ci_pct"]),
                         (0.581, 0.409, 0.816, 99.5))
        self.assertEqual(effect["value"]["ratio_unit"], "1")
        difference, = clinical["differences"]
        self.assertAlmostEqual(difference["difference_pp"], 100 * (79 / 911 - 79 / 904))
        self.assertAlmostEqual(difference["ci95_pp"][0], -2.680570522241117, places=8)
        self.assertAlmostEqual(difference["ci95_pp"][1], 2.542995599910959, places=8)
        self.assertFalse(q["affects_strategy_scores"] or clinical["pooled"])
        self.assertEqual(card["metric_coverage"]["candidate_safety_groups"], 1)
        self.assertEqual(card["metric_coverage"]["scored_count"], 0)
        self.assertIsNone(q["economics"]["forecast"]["revenue_rub"])
        for risk in clinical["risks"]:
            self.assertEqual(risk["source"]["source_sha256"], MANIFEST["NCT02032823"]["sha256"])
            self.assertTrue(risk["source"]["locator"].startswith("resultsSection."))
        saved = self.data / "decisions-v5" / run_id / (card["key"] + ".json")
        before = saved.read_bytes()
        restored = hub.dispatch("card", dict(id=run_id, key=card["key"]))
        self.assertEqual(restored["quantitative_analysis"], q)
        self.assertNotIn("quantitative_analysis", {node["id"] for node in restored["trace"]["nodes"]})
        self.assertIn("quantitative_analysis", {node["id"] for node in restored["research_trace"]["nodes"]})
        self.assertIn(["evidence", "quantitative_analysis"], restored["research_trace"]["edges"])
        self.assertEqual(restored["research_trace"]["core_hash"], restored["trace"]["hash"])
        html = decision_export.report(run_id)["html"]
        for text in ("79 из 911", "79 из 904", "Разность рисков",
                     "NCT02032823", "resultsSection.adverseEventsModule.eventGroups[0]"):
            self.assertIn(text, html)
        self.assertRegex(html, r"99[.,]5%")
        self.assertEqual(before, saved.read_bytes())
        self.network.assert_not_called()

    def test_ember_three_keeps_regimen_safety_and_subgroup_effect_separate(self):
        _, card, _ = self.replay("NCT04975308", "Imlunestrant")
        clinical = card["quantitative_analysis"]["clinical"]
        candidate = [r for r in clinical["risks"] if r["scope"] == "candidate"]
        regimen = [r for r in clinical["risks"] if r["scope"] == "regimen"]
        self.assertEqual([(r["affected"], r["at_risk"]) for r in candidate], [(46, 327)])
        self.assertEqual([(r["affected"], r["at_risk"]) for r in regimen], [(42, 208)])
        self.assertEqual(clinical["differences"], [])
        effects = clinical["reported_effects"]
        self.assertEqual(sorted(r["value"]["estimate"] for r in effects), [0.617, 0.867])
        self.assertTrue(any("ESR1" in r["value"]["endpoint"] for r in effects))
        self.assertFalse(any("Abemaciclib" in str(r["value"]["candidate_arm"]) for r in effects))
        self.assertFalse(card["policy"]["implementation"]["allowed"])

    def test_single_arm_enrollment_never_becomes_observed_zero_events(self):
        nct = "NCT05768347"
        name = "Adoptive Cell Therapy with Tumor-infiltrating Lymphocytes (TIL)"
        _, card, _ = self.replay(nct, name, kind="cell")
        clinical = card["quantitative_analysis"]["clinical"]
        self.assertEqual(clinical["risks"], [])
        design, = clinical["design_scenarios"]
        self.assertEqual((design["observed_events"], design["assumed_events"], design["assumed_evaluable"]),
                         (None, 0, 9))
        self.assertAlmostEqual(design["upper95_percent"], 100 * (1 - 0.05 ** (1 / 9)))
        self.assertEqual(design["status"], "conditional_design")
        self.assertIn("primary_results_missing", card["quantitative_analysis"]["gap_codes"])

    def test_missing_and_invalid_safety_denominators_are_withheld_end_to_end(self):
        nct = "NCT02032823"
        for denominator in (None, 0, -1, 78, True, "911"):
            with self.subTest(denominator=denominator):
                raw = raw_record(nct)
                group = raw["resultsSection"]["adverseEventsModule"]["eventGroups"][0]
                if denominator is None:
                    group.pop("seriousNumAtRisk")
                else:
                    group["seriousNumAtRisk"] = denominator
                _, card, _ = self.replay(nct, "Olaparib", study=parsed_record(nct, raw))
                q = card["quantitative_analysis"]
                self.assertFalse(any(r["scope"] == "candidate" for r in q["clinical"]["risks"]))
                self.assertEqual(q["clinical"]["differences"], [])
                self.assertIn("candidate_safety_missing", q["gap_codes"])

    def test_mixed_cohort_withholds_quantitative_attribution(self):
        _, card, _ = self.replay("NCT02032823", "Olaparib")
        # Explicit negative control: a copied card is labelled as a mixed cohort.
        control = deepcopy(card)
        control["research_scope"]["cohort_status"]["NCT02032823"] = "mixed_indications"
        result = decision_quantitative.analyze(control, {"NCT02032823": parsed_record("NCT02032823")})
        self.assertEqual(result["clinical"]["risks"], [])
        self.assertEqual(result["clinical"]["reported_effects"], [])
        self.assertEqual(result["clinical"]["differences"], [])
        self.assertEqual(result["clinical"]["design_scenarios"], [])
        self.assertEqual(result["clinical"]["protocols"][0]["enrollment_scope"], "whole_protocol")

    def test_changed_provenance_never_forms_a_paired_safety_difference(self):
        _, card, _ = self.replay("NCT02032823", "Olaparib")
        study = parsed_record("NCT02032823")
        study["source_sha256"] = "0" * 64
        result = decision_quantitative.analyze(card, {"NCT02032823": study})
        self.assertEqual(result["clinical"]["differences"], [])
        self.assertIn("safety_comparison_unavailable", result["gap_codes"])

    def test_label_quantities_reach_ovarian_dossier_without_cash_forecast(self):
        run_id, card, _ = self.replay("NCT01081951", "Olaparib")
        economy = card["quantitative_analysis"]["economics"]
        quantity, = economy["quantities"]
        self.assertEqual(quantity["inputs"], dict(tablets_per_day=4, tablets_per_pack=56))
        self.assertEqual(quantity["value"], 14)
        self.assertEqual(quantity["study"], "NCT01081951")
        self.assertEqual([r["value"] for r in economy["scenarios"]], [2, 4, 6])
        self.assertFalse(economy["teaching_defaults_used"])
        self.assertIsNone(economy["forecast"]["revenue_rub"])
        html = decision_export.report(run_id)["html"]
        for text in ("14", "дней на упаковку", "эквивалентов упаковки",
                     "Lynparza_100-150_OKhLP.pdf", "нет проверенной оценки"):
            self.assertIn(text, html)

    def test_terminated_single_arm_control_has_no_design_safety_scenario(self):
        nct = "NCT05768347"
        raw = raw_record(nct)
        raw["protocolSection"]["statusModule"].update(
            overallStatus="TERMINATED",
            whyStopped="Synthetic negative control for release testing; not a registry fact.")
        _, card, _ = self.replay(nct,
            "Adoptive Cell Therapy with Tumor-infiltrating Lymphocytes (TIL)",
            kind="cell", study=parsed_record(nct, raw))
        self.assertEqual(card["triage"]["bucket"], "hold")
        self.assertEqual(card["quantitative_analysis"]["clinical"]["design_scenarios"], [])
        self.assertFalse(card["policy"]["implementation"]["allowed"])

    def test_actual_spark_termination_remains_a_hold_with_posted_results(self):
        nct = "NCT03318523"
        source = raw_record(nct)["protocolSection"]["statusModule"]
        self.assertEqual(source["overallStatus"], "TERMINATED")
        self.assertIn("primary outcome", source["whyStopped"])
        self.assertIn("cinpanemab", source["whyStopped"])
        run_id, card, _ = self.replay(nct, "BIIB054")
        self.assertEqual(card["clinical"][0]["why_stopped"], source["whyStopped"])
        self.assertIn("cinpanemab", decision_export.report(run_id)["html"])
        self.assertEqual(card["triage"]["bucket"], "hold")
        self.assertTrue(card["context"]["stopped"])
        self.assertFalse(card["policy"]["implementation"]["allowed"])
        protocols = card["quantitative_analysis"]["clinical"]["protocols"]
        self.assertEqual(protocols[0]["status"], "TERMINATED")
        self.assertEqual(protocols[0]["source"]["source_sha256"], MANIFEST[nct]["sha256"])
        self.assertIn("показани", card["triage"]["change_if"])
        self.assertEqual(card["quantitative_analysis"]["clinical"]["design_scenarios"], [])

    def test_future_registry_version_cannot_supply_current_numbers(self):
        nct = "NCT02032823"
        raw = raw_record(nct)
        raw["protocolSection"]["statusModule"]["lastUpdatePostDateStruct"]["date"] = "2027-01-01"
        _, card, _ = self.replay(nct, "Olaparib", study=parsed_record(nct, raw))
        clinical = card["quantitative_analysis"]["clinical"]
        self.assertEqual(clinical["risks"], [])
        self.assertEqual(clinical["reported_effects"], [])
        self.assertEqual(clinical["protocols"], [])
        self.assertFalse(card["policy"]["implementation"]["allowed"])

    def test_fast_has_no_full_quantitative_claim(self):
        _, fast, fast_report = self.replay("NCT02032823", "Olaparib", mode="fast")
        _, full, full_report = self.replay("NCT02032823", "Olaparib")
        self.assertNotIn("quantitative_analysis", fast)
        self.assertEqual(fast["research_plan"]["stop"]["code"], "fast_mode")
        self.assertTrue(full["quantitative_analysis"]["clinical"]["risks"])
        self.assertEqual(fast_report["status"]["source_health"]["research_depth"]["fast"], 1)
        self.assertEqual(full_report["status"]["source_health"]["research_depth"]["full"], 1)


if __name__ == "__main__":
    unittest.main()
