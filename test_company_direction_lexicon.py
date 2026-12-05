"""Bounded vocabulary integration tests; all source probes below are synthetic.

Pinned ontology rows and original Gene bytes are real vocabulary evidence.
They are never clinical data. Network and models are disabled.
"""
from copy import deepcopy
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import shutil
import socket
import tempfile
import unittest
from unittest.mock import patch

import semantic_lexicon as lex
import semantic_query as sq
import semantic_enforcement as enforcement
import semantic_candidate_scope as candidates

ROOT = Path(__file__).parent
NOW = "2026-12-04"
WINDOW = "2000-01-01 to 2026-12-04"
NETWORK_ATTEMPTS = []


def deny_network(*args, **kwargs):
    NETWORK_ATTEMPTS.append("socket.connect")
    raise AssertionError("This qualification is offline")


@lru_cache(maxsize=128)
def _compile(question, as_of=NOW):
    return sq.compile_query(question, today=as_of, use_model=False, as_of_explicit=True)


def compile_query(question, as_of=NOW):
    return deepcopy(_compile(question, as_of))


def reset_caches():
    for obj in (lex.mesh, lex.catalog, lex.direction_vocabulary, lex.ontology_alias_index,
                sq._patterns, enforcement.aliases, _compile):
        obj.cache_clear()


def source(names, condition, **extra):
    """Deliberately synthetic fields for strict source admission checks."""
    row = dict(name=" / ".join(names), interventions=list(names),
               source_interventions=list(names), source_conditions=[condition],
               title="Synthetic scope probe", source_title="Synthetic scope probe",
               nct="NCT00000001", event="trial_update", date="2025-01-01",
               countries=["US"], phase="PHASE3", kind="molecule",
               source="synthetic test source; no observations",
               url="https://example.invalid/scope-probe",
               source_intervention_records=[
                   {"name": name, "type": "DRUG", "description": ""} for name in names],
               test_evidence_class="synthetic_scope_probe_no_clinical_outcomes")
    row.update(extra)
    return row


def group(name):
    return dict(key="synthetic:" + name, name=name, aliases=[name], indices=[0])


class Offline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.guard = patch.object(socket.socket, "connect", deny_network)
        cls.guard.start()

    @classmethod
    def tearDownClass(cls):
        cls.guard.stop()
        if NETWORK_ATTEMPTS:
            raise AssertionError("Unexpected network attempt")


class ExactVocabularyTests(Offline):
    def test_six_original_questions_keep_meaning_and_ambiguity(self):
        cases = [
            ("Семаглутид при ожирении.", "admitted", ["Obesity"], ["semaglutide"], [], []),
            ("Иматиниб при хроническом миелоидном лейкозе.", "admitted",
             ["Chronic Myeloid Leukemia"], ["imatinib"], [], []),
            ("Такролимус при трансплантации почки.", "admitted",
             ["Kidney Transplantation"], ["tacrolimus"], [], []),
            ("Лопинавир и ритонавир при ВИЧ.", "needs_clarification",
             ["HIV Infections"], ["lopinavir", "ritonavir"], [], []),
            ("PSMA при раке предстательной железы.", "admitted",
             ["Prostate Cancer"], [], ["PSMA"], []),
            ("CAR-T при диффузной крупноклеточной B-клеточной лимфоме.", "admitted",
             ["Diffuse Large B-Cell Lymphoma"], [], [], ["car_t"]),
        ]
        for q, status, disease, products, targets, modalities in cases:
            with self.subTest(question=q):
                c = compile_query(q)
                self.assertEqual(status, c["status"])
                self.assertTrue(sq.validate(c)["valid"])
                self.assertEqual(q, c["question"])
                for key, value in (("conditions", disease), ("products", products),
                                   ("targets", targets), ("modalities", modalities)):
                    self.assertEqual(value, c["retrieval"][key])
                for e in c["entities"]:
                    s = e["source"]
                    self.assertEqual(q[s["start"]:s["end"]], s["text"])
        held = compile_query(cases[3][0])
        self.assertIn("multiple_products_need_separate_or_explicit_regimen_scope",
                      [v["reason"] for v in held["unresolved"]])

    def test_russian_both_b_scripts_do_not_collapse_to_generic_lymphoma(self):
        for phrase in ("диффузной крупноклеточной B-клеточной лимфоме",
                       "диффузной крупноклеточной В-клеточной лимфоме",
                       "диффузной В-крупноклеточной лимфоме"):
            c = compile_query("CAR-T при " + phrase + ".")
            self.assertEqual("admitted", c["status"])
            self.assertEqual(["Diffuse Large B-Cell Lymphoma"], c["retrieval"]["conditions"])

    def test_generic_lymphoma_is_not_promoted_to_dlbcl(self):
        c = compile_query("CAR-T при B-клеточной лимфоме.")
        self.assertEqual(["B-Cell Lymphoma"], c["retrieval"]["conditions"])

    def test_cml_has_exact_source_identifier_and_no_diagnosis_inference(self):
        row = next(r for r in lex.catalog() if r["label"] == "Chronic Myeloid Leukemia")
        self.assertIn("MESH:D015464", row["ontology_ids"])
        self.assertFalse(row["clinical_diagnosis_inferred"])
        c = compile_query("Иматиниб при хроническом миелоидном лейкозе.")
        disease = next(r for r in c["constraints"] if r["kind"] == "disease")
        self.assertEqual("Chronic Myeloid Leukemia", disease["value"])
        self.assertIn("MESH:D015464", disease["ontology_ids"])

    def test_atypical_or_bcr_abl_negative_cml_remains_unresolved(self):
        for q in ("Иматиниб при атипичном хроническом миелоидном лейкозе.",
                  "Иматиниб при BCR-ABL отрицательном хроническом миелоидном лейкозе.",
                  "Иматиниб при остром миелоидном лейкозе."):
            c = compile_query(q)
            self.assertNotEqual("admitted", c["status"])
            self.assertTrue(c["unresolved"])

    def test_kidney_transplantation_is_a_procedure_context(self):
        row = next(r for r in lex.catalog() if r["label"] == "Kidney Transplantation")
        self.assertEqual("procedure_context", row["query_scope_domain"])
        self.assertFalse(row["clinical_diagnosis_inferred"])
        self.assertEqual(["MESH:D016030"], row["ontology_ids"])
        self.assertTrue(all(t.startswith("E") for r in row["source_concept_metadata"] for t in r["trees"]))
        meta = lex.manifest()["bounded_direction_vocabulary"]
        item = next(r for r in meta["concepts"] if r["canonical"] == "Kidney Transplantation")
        self.assertEqual("procedure_context", item["domain"])
        self.assertTrue(all(t.startswith("E") for r in item["source_categories"] for t in r["trees"]))
        c = compile_query("Такролимус при хронической болезни почек.")
        self.assertEqual(["Chronic Kidney Disease"], c["retrieval"]["conditions"])

    def test_no_brand_form_or_liraglutide_equivalence(self):
        row = next(r for r in lex.catalog() if r["label"] == "tacrolimus")
        self.assertNotIn("Лироктас", row["aliases"])
        self.assertNotIn("liraglutide", row["aliases"])
        for q in ("Лироктас при трансплантации почки.", "Лираглутид при ожирении."):
            c = compile_query(q)
            self.assertNotEqual("admitted", c["status"])
            self.assertNotIn("tacrolimus", c["retrieval"]["products"])

    def test_psma_is_a_target_with_exact_official_aliases(self):
        for term in ("PSMA", "FOLH1", "Glutamate Carboxypeptidase II"):
            c = compile_query(term + " при раке предстательной железы.")
            self.assertEqual("admitted", c["status"])
            self.assertEqual(["PSMA"], c["retrieval"]["targets"])
            self.assertEqual([], c["retrieval"]["products"])
            self.assertEqual([], c["retrieval"]["mechanisms"])
            self.assertEqual([], c["retrieval"]["modalities"])

    def test_psa_paralog_and_partial_strings_are_not_psma(self):
        for term in ("PSA", "FOLH1B", "notPSMA", "PSMAderivative"):
            c = compile_query(term + " при раке предстательной железы.")
            self.assertEqual([], c["retrieval"]["targets"])
            self.assertNotEqual("admitted", c["status"])

    def test_exclusion_country_phase_and_window_are_preserved(self):
        c = compile_query("Иматиниб при хроническом миелоидном лейкозе, исключая США, "
                          "фаза III, 2020-01-01 to 2020-12-31.")
        self.assertEqual("admitted", c["status"])
        r = c["retrieval"]
        self.assertEqual(["PHASE3"], r["phases"])
        self.assertEqual(("2020-01-01", "2020-12-31"), (r["start"], r["end"]))
        self.assertNotIn("US", r["countries"])
        self.assertIn({"kind": "country", "value": "US"},
                      [{k: e[k] for k in ("kind", "value")} for e in r["exclusions"]])

    def test_explicit_italy_remains_it(self):
        c = compile_query("Иматиниб при хроническом миелоидном лейкозе, только фаза III "
                          "в Италии с 2020-01-01 по 2020-12-31.")
        self.assertEqual("admitted", c["status"])
        self.assertEqual(["IT"], c["retrieval"]["countries"])
        self.assertEqual(["PHASE3"], c["retrieval"]["phases"])

    def test_target_exclusion_remains_typed(self):
        c = compile_query("CAR-T при диффузной крупноклеточной B-клеточной лимфоме, исключая PSMA.")
        self.assertEqual("admitted", c["status"])
        self.assertEqual([], c["retrieval"]["targets"])
        self.assertIn(("target", "PSMA"), [(v["kind"], v["value"]) for v in c["retrieval"]["exclusions"]])

    def test_historical_cutoff_is_not_reset_by_current_vocabulary(self):
        c = compile_query("На 2018-08-31 такролимус при трансплантации почки.", "2018-08-31")
        self.assertEqual("admitted", c["status"])
        self.assertEqual("2018-08-31", c["as_of"])
        self.assertEqual("2018-08-31", c["retrieval"]["end"])
        self.assertFalse(lex.manifest()["bounded_direction_vocabulary"]["historical_source_version_established"])

    def test_unknown_clinical_qualifier_and_contradiction_stay_held(self):
        for q in ("Иматиниб при хроническом миелоидном лейкозе у взрослых старше 50 лет.",
                  "Такролимус при трансплантации почки, исключая такролимус."):
            c = compile_query(q)
            self.assertNotEqual("admitted", c["status"])
            self.assertTrue(c["unresolved"])

    def test_regimen_component_is_not_a_chemical_alias(self):
        c = compile_query("Лопинавир плюс ритонавир при ВИЧ.")
        self.assertEqual("admitted", c["status"])
        self.assertEqual(["lopinavir"], c["retrieval"]["products"])
        self.assertEqual([("lopinavir", "primary"), ("ritonavir", "regimen_component")],
                         [(v["canonical"], v["role"]) for v in c["analysis"]["asset_roles"]])
        l = next(r for r in lex.catalog() if r["label"] == "lopinavir")
        self.assertNotIn("ritonavir", l["aliases"])
        self.assertFalse(l["identity_decision"])

    def test_prior_therapy_does_not_become_a_primary_product(self):
        c = compile_query("Такролимус при трансплантации почки после предшествующей терапии ритонавиром.")
        self.assertEqual(["tacrolimus"], c["retrieval"]["products"])
        self.assertNotEqual("admitted", c["status"])
        self.assertTrue(c["unresolved"])

    def test_repeat_is_deterministic_without_models(self):
        q = "Такролимус при трансплантации почки."
        a = sq.compile_query(q, today=NOW, use_model=False, as_of_explicit=True)
        b = sq.compile_query(q, today=NOW, use_model=False, as_of_explicit=True)
        self.assertEqual(a["interpretation_hash"], b["interpretation_hash"])
        self.assertEqual(a["retrieval"], b["retrieval"])
        self.assertEqual([], NETWORK_ATTEMPTS)


class SourceAdmissionTests(Offline):
    def test_specific_cml_source_passes_generic_or_other_subtype_does_not(self):
        c = compile_query("Иматиниб при хроническом миелоидном лейкозе. " + WINDOW)
        for condition, expected in (("Chronic Myeloid Leukemia", True), ("Leukemia", False),
                                    ("Chronic Lymphocytic Leukemia", False), ("Acute Myeloid Leukemia", False)):
            with self.subTest(condition=condition):
                verdict = enforcement.record_verdict(source(["imatinib"], condition), c)
                self.assertEqual(expected, verdict["passed"])
                self.assertFalse(verdict["clinical_effect_admission"])

    def test_specific_dlbcl_cannot_be_proven_by_generic_b_cell_lymphoma(self):
        c = compile_query("CAR-T при диффузной крупноклеточной B-клеточной лимфоме. " + WINDOW)
        for condition, expected in (("Diffuse Large B-Cell Lymphoma", True), ("B-Cell Lymphoma", False)):
            row = source(["CandidateAlpha"], condition, title="CAR-T cell trial")
            self.assertEqual(expected, enforcement.record_verdict(row, c)["passed"])

    def test_transplant_context_is_not_ckd_source_evidence(self):
        c = compile_query("Такролимус при трансплантации почки. " + WINDOW)
        for condition, expected in (("Kidney Transplantation", True), ("Renal Transplantation", True),
                                    ("Chronic Kidney Disease", False)):
            self.assertEqual(expected, enforcement.record_verdict(source(["tacrolimus"], condition), c)["passed"])

    def test_product_candidate_requires_its_own_name(self):
        c = compile_query("Такролимус при трансплантации почки. " + WINDOW)
        row = source(["tacrolimus", "Placebo"], "Kidney Transplantation")
        result = candidates.scope_groups([group("tacrolimus"), group("Placebo")], [row], c)
        self.assertEqual(["tacrolimus"], [v["name"] for v in result["groups"]])
        self.assertEqual(["Placebo"], [v["name"] for v in result["excluded"]])
        self.assertFalse(result["groups"][0]["semantic_candidate_scope"]["clinical_claim_admission"])
        self.assertEqual(["tacrolimus", "Placebo"], row["interventions"])

    def test_trial_topic_does_not_assign_psma_to_every_intervention(self):
        c = compile_query("PSMA при раке предстательной железы. " + WINDOW)
        row = source(["CandidateAlpha", "CandidateBeta"], "Prostate Cancer",
                     title="PSMA trial for prostate cancer")
        before = deepcopy(row)
        self.assertTrue(enforcement.record_verdict(row, c)["passed"])
        result = candidates.scope_groups([group("CandidateAlpha"), group("CandidateBeta")], [row], c)
        self.assertEqual([], result["groups"])
        self.assertEqual(2, len(result["excluded"]))
        self.assertEqual(before, row)

    def test_only_linked_own_psma_targeting_passes_candidate_gate(self):
        c = compile_query("PSMA при раке предстательной железы. " + WINDOW)
        row = source(["CandidateAlpha", "CandidateBeta"], "Prostate Cancer",
                     title="PSMA trial for prostate cancer")
        row["source_intervention_records"][0]["description"] = "Investigational agent that targets PSMA."
        result = candidates.scope_groups([group("CandidateAlpha"), group("CandidateBeta")], [row], c)
        self.assertEqual(["CandidateAlpha"], [v["name"] for v in result["groups"]])
        proof = result["groups"][0]["semantic_candidate_scope"]
        self.assertFalse(proof["effect_transfer_allowed"])
        self.assertFalse(proof["identity_assertion"])

    def test_prior_or_negative_target_does_not_prove_candidate_target(self):
        c = compile_query("PSMA при раке предстательной железы. " + WINDOW)
        for text in ("Prior therapy targets PSMA.", "This agent does not target PSMA.",
                     "The patients were PSMA-negative.", "The comparator targets PSMA."):
            row = source(["CandidateAlpha", "comparator"], "Prostate Cancer",
                         title="PSMA trial for prostate cancer")
            row["source_intervention_records"][0]["description"] = text
            result = candidates.scope_groups([group("CandidateAlpha")], [row], c)
            self.assertEqual([], result["groups"], text)

    def test_source_target_alias_without_candidate_adapter_is_honestly_held(self):
        c = compile_query("FOLH1 при раке предстательной железы. " + WINDOW)
        row = source(["CandidateAlpha"], "Prostate Cancer", title="FOLH1 trial",
                     source_intervention_records=[{"name": "CandidateAlpha", "type": "DRUG",
                                                   "description": "This agent targets FOLH1."}])
        self.assertTrue(enforcement.record_verdict(row, c)["passed"])
        # The existing target property adapter requires literal PSMA. No alias
        # edge is silently transplanted into candidate-specific evidence.
        self.assertEqual([], candidates.scope_groups([group("CandidateAlpha")], [row], c)["groups"])

    def test_psma_exclusion_cannot_be_proven_by_absence(self):
        c = compile_query("CAR-T при диффузной крупноклеточной B-клеточной лимфоме, исключая PSMA. " + WINDOW)
        row = source(["CandidateAlpha"], "Diffuse Large B-Cell Lymphoma",
                     title="CAR-T study",
                     source_intervention_records=[{"name": "CandidateAlpha", "type": "BIOLOGICAL",
                                                   "description": "Autologous CAR-T cells."}])
        result = candidates.scope_groups([group("CandidateAlpha")], [row], c)
        self.assertEqual([], result["groups"])
        checks = result["excluded"][0]["checks"]
        ex = next(v for v in checks if v.get("kind") == "target" and v.get("polarity") == "exclude")
        self.assertFalse(ex["passed"])

    def test_regimen_requires_same_arm_not_prior_exposure(self):
        c = compile_query("Лопинавир плюс ритонавир при ВИЧ. " + WINDOW)
        row = source(["lopinavir", "ritonavir"], "HIV Infections")
        for v in row["source_intervention_records"]:
            v["armGroupLabels"] = ["combination"]
        good = enforcement.record_verdict(row, c)
        self.assertTrue(good["passed"])
        row["source_intervention_records"][1]["armGroupLabels"] = ["prior"]
        row["title"] = "Previous lopinavir plus ritonavir; current trial of lopinavir."
        bad = enforcement.record_verdict(row, c)
        self.assertFalse(bad["passed"])
        self.assertFalse(next(v for v in bad["checks"] if v["kind"] == "regimen_components")["passed"])

    def test_explicit_date_country_phase_rejects_mismatched_source(self):
        c = compile_query("Иматиниб при хроническом миелоидном лейкозе, только фаза III "
                          "в Италии с 2020-01-01 по 2020-12-31.")
        good = source(["imatinib"], "Chronic Myeloid Leukemia", countries=["IT"], date="2020-06-01")
        self.assertTrue(enforcement.record_verdict(good, c)["passed"])
        for key, value in (("countries", ["RU"]), ("phase", "PHASE2"), ("date", "2021-01-01")):
            bad = dict(good, **{key: value})
            self.assertFalse(enforcement.record_verdict(bad, c)["passed"])

    def test_current_ontology_does_not_admit_later_source(self):
        c = compile_query("На 2018-08-31 такролимус при трансплантации почки.", "2018-08-31")
        self.assertFalse(enforcement.record_verdict(source(["tacrolimus"], "Kidney Transplantation"), c)["passed"])


class PinnedProvenanceTests(Offline):
    def tearDown(self):
        reset_caches()

    def isolated_assets(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        folder = root / "fixtures/semantic_query"
        folder.mkdir(parents=True)
        for name in ("mesh2026.json.gz", "bounded-direction-lexicon-v1.json", "ncbi-gene-2346-20261204.json"):
            shutil.copyfile(ROOT / "fixtures/semantic_query" / name, folder / name)
        reset_caches()
        context = patch.object(lex, "__file__", str(root / "semantic_lexicon.py"))
        context.start()
        self.addCleanup(context.stop)
        return root

    def test_real_primary_gene_bytes_and_pinned_mesh_rows(self):
        meta = lex.direction_vocabulary()
        self.assertTrue(meta["valid"], meta.get("reason"))
        self.assertEqual(7, len(meta["entries"]))
        body = (ROOT / lex.DIRECTION_TARGET_FILE).read_bytes()
        self.assertEqual(meta["target_source_sha256"], hashlib.sha256(body).hexdigest())
        row = json.loads(body)["result"]["2346"]
        self.assertEqual("FOLH1", row["name"])
        self.assertEqual(9606, row["organism"]["taxid"])
        self.assertIn("PSMA", row["otheraliases"].split(", "))
        proof = json.loads((ROOT / lex.DIRECTION_PROOF_FILE).read_bytes())
        by_id = {r["id"]: r for r in lex.mesh()["records"]}
        for ident, expected in proof["mesh"]["selected_records"].items():
            self.assertEqual(expected, by_id[ident])
        self.assertFalse(meta["clinical_evidence"])
        self.assertFalse(meta["identity_decision"])

    def test_missing_provenance_disables_only_extension(self):
        root = self.isolated_assets()
        (root / lex.DIRECTION_PROOF_FILE).unlink()
        state = lex.direction_vocabulary()
        self.assertFalse(state["valid"])
        labels = {r["label"] for r in lex.catalog()}
        self.assertNotIn("PSMA", labels)
        self.assertNotIn("tacrolimus", labels)
        self.assertIn("Obesity", labels)

    def test_target_body_tamper_fails_closed(self):
        root = self.isolated_assets()
        path = root / lex.DIRECTION_TARGET_FILE
        path.write_bytes(path.read_bytes() + b"\n")
        state = lex.direction_vocabulary()
        self.assertFalse(state["valid"])
        self.assertEqual("lexicon_target_source_hash", state["reason"])

    def test_curated_proof_tamper_fails_closed(self):
        root = self.isolated_assets()
        path = root / lex.DIRECTION_PROOF_FILE
        obj = json.loads(path.read_bytes())
        obj["entries"][0]["canonical"] = "Leukemia"
        path.write_text(json.dumps(obj))
        state = lex.direction_vocabulary()
        self.assertFalse(state["valid"])
        self.assertEqual("lexicon_provenance_hash", state["reason"])

    def test_derived_mesh_change_fails_closed(self):
        root = self.isolated_assets()
        path = root / "fixtures/semantic_query/mesh2026.json.gz"
        path.write_bytes(path.read_bytes() + b"\x00")
        state = lex.direction_vocabulary()
        self.assertFalse(state["valid"])
        self.assertEqual("lexicon_mesh_source_changed", state["reason"])

    def test_symlink_target_is_not_a_source_reference(self):
        root = self.isolated_assets()
        path = root / lex.DIRECTION_TARGET_FILE
        saved = path.with_suffix(".original")
        path.rename(saved)
        path.symlink_to(saved)
        state = lex.direction_vocabulary()
        self.assertFalse(state["valid"])
        self.assertEqual("lexicon_provenance_symlink", state["reason"])


if __name__ == "__main__":
    unittest.main()
