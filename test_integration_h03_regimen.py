"""Independent synthetic controls for an optional added component in own METHODS."""
from copy import deepcopy
import unittest
from semantic_predicates import _regimen

PRIMARY="addimab"
COMPONENTS=["basealpha","basebeta"]
COMPILED={"analysis":{"asset_roles":[{"canonical":PRIMARY,"role":"primary"}]+
    [{"canonical":name,"role":"regimen_component"} for name in COMPONENTS]}}
ASSIGN="We conducted an open-label phase 2 study to compare the efficacy and safety of basealpha and basebeta with or without addimab in patients with metastatic breast cancer."

def record(methods=ASSIGN,**extra):
    value={"event":"publication","source_is_primary":True,
        "source_title":"An own trial of addimab in breast cancer.",
        "source_abstract":methods,"source_abstract_sections":[{"label":"METHODS","nlm_category":"METHODS","text":methods}]}
    value.update(extra);return value

class OptionalRegimenSourceTests(unittest.TestCase):
    def verdict(self,source,compiled=None):
        rows=_regimen(source,compiled or COMPILED)
        self.assertEqual(len(rows),1)
        return rows[0]

    def test_explicit_own_trial_optional_component_is_source_bound(self):
        v=self.verdict(record())
        self.assertTrue(v["passed"]);self.assertEqual(v["basis"],"own_cohort_optional_component_assignment")
        e=v["evidence"][0]
        self.assertEqual(e["backbone"],COMPONENTS);self.assertEqual(e["added_component"],PRIMARY)
        self.assertTrue(e["with_added_component_explicit"]);self.assertTrue(e["without_added_component_explicit"])
        self.assertIn(e["source_quote"],ASSIGN)
        for span in e["source_name_spans"]:
            self.assertEqual(ASSIGN[span["start"]:span["end"]].casefold(),span["name"].casefold())
        self.assertFalse(e["identity_assertion"]);self.assertFalse(e["clinical_effect_admission"]);self.assertFalse(e["effect_transfer_allowed"])

    def test_assignment_variants_and_reordered_backbone(self):
        examples=[
            "Patients were randomly assigned to receive basealpha and basebeta with or without addimab.",
            "We randomized patients to receive basebeta and basealpha with or without ADDIMAB.",
            "This trial compared basealpha/basebeta with/without addimab.",
            "Our study evaluated basealpha, and basebeta with or without addimab.",
        ]
        for text in examples:
            with self.subTest(text=text):self.assertTrue(self.verdict(record(text))["passed"])

    def test_labeled_colon_methods_is_admitted_without_background_transfer(self):
        text="BACKGROUND: Previous studies used basealpha and basebeta with or without addimab. METHODS: "+ASSIGN+" RESULTS: Outcome assessment remains descriptive."
        v=self.verdict(record(text,source_abstract_sections=[]))
        self.assertTrue(v["passed"])
        self.assertTrue(all(x["source_locator"].startswith("source_abstract:") for x in v["evidence"]))

    def test_prior_exposure_exclusions_and_negation_cannot_establish_current_regimen(self):
        examples=[
            "Patients who previously received basealpha and basebeta with or without addimab were enrolled.",
            "Patients who received basealpha and basebeta with or without addimab were enrolled.",
            "Patients had received basealpha and basebeta with or without addimab before enrollment.",
            "Prior patients were assigned to receive basealpha and basebeta with or without addimab.",
            "We conducted a study to compare prior basealpha and basebeta with or without addimab.",
            "Patients receiving basealpha and basebeta with or without addimab were excluded.",
            "Excluded patients were assigned to basealpha and basebeta with or without addimab.",
            "Patients were not assigned to receive basealpha and basebeta with or without addimab.",
            "Patients were not randomly assigned to receive basealpha and basebeta with or without addimab.",
            "We did not conduct a study to compare basealpha and basebeta with or without addimab.",
            "This trial did not compare basealpha and basebeta with or without addimab.",
            "We conducted a study to compare no basealpha and basebeta with or without addimab.",
            "Exclusion criteria:\nPatients were assigned to basealpha and basebeta with or without addimab.",
        ]
        for text in examples:
            with self.subTest(text=text):self.assertFalse(self.verdict(record(text))["passed"])

    def test_distinct_arms_or_noncontiguous_mentions_are_not_one_backbone(self):
        examples=[
            "Patients were assigned basealpha in one arm and basebeta with or without addimab in another arm.",
            "Patients were assigned basealpha versus basebeta with or without addimab.",
            "We conducted a study to compare basealpha after basebeta with or without addimab.",
            "We conducted a study to compare addimab and basealpha with or without basebeta.",
            "Patients were assigned basealpha, an unrelated treatment, and basebeta with or without addimab.",
        ]
        for text in examples:
            with self.subTest(text=text):self.assertFalse(self.verdict(record(text))["passed"])

    def test_counts_or_descriptive_lists_do_not_supply_treatment_assignment(self):
        examples=[
            "There were 30 basealpha and 12 basebeta with or without 7 addimab records.",
            "Patients were assigned 30 basealpha and 12 basebeta with or without addimab.",
            "Patients were assigned basealpha and basebeta with or without 7 addimab records.",
            "Counts of patients receiving basealpha and basebeta with or without addimab were reported.",
            "The table lists basealpha and basebeta with or without addimab.",
        ]
        for text in examples:
            with self.subTest(text=text):self.assertFalse(self.verdict(record(text))["passed"])

    def test_background_results_title_or_arbitrary_fulltext_are_not_methods(self):
        for label in ("BACKGROUND","RESULTS","DISCUSSION","CONCLUSIONS"):
            source=record(ASSIGN,source_abstract_sections=[{"label":label,"nlm_category":label,"text":ASSIGN}])
            with self.subTest(label=label):self.assertFalse(self.verdict(source)["passed"])
        source=record("",source_title=ASSIGN,source_text=ASSIGN,source_abstract_sections=[])
        self.assertFalse(self.verdict(source)["passed"])
        self.assertFalse(self.verdict(record(source_is_primary=False))["passed"])

    def test_unknown_extra_primary_or_missing_component_stays_held(self):
        extra=deepcopy(COMPILED);extra["analysis"]["asset_roles"].append({"canonical":"othermab","role":"primary"})
        self.assertFalse(self.verdict(record(),extra)["passed"])
        self.assertFalse(self.verdict(record(ASSIGN.replace(" and basebeta","")))["passed"])
        self.assertFalse(self.verdict(record(ASSIGN.replace("with or without addimab","without addimab")))["passed"])

    def test_existing_explicit_plus_and_shared_registry_arms_remain_compatible(self):
        source=record("Patients received addimab plus basealpha and basebeta.")
        self.assertTrue(self.verdict(source)["passed"])
        source={"event":"clinical","source_intervention_records":[
            {"name":name,"armGroupLabels":["Experimental"]} for name in [PRIMARY,*COMPONENTS]]}
        v=self.verdict(source);self.assertTrue(v["passed"]);self.assertEqual(v["source_arm_labels"],["Experimental"])
        self.assertNotIn("held_evidence",v)  # Existing shared-arm contract stays identical.
        source["source_intervention_records"][-1]["armGroupLabels"]=["Comparator"]
        self.assertFalse(self.verdict(source)["passed"])

class FullRegimenScopeNegativeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from semantic_query import compile_query
        cls.compiled=compile_query(
            "На 21.01.2011 разберите сигнал iniparib плюс gemcitabine/carboplatin при метастатическом TNBC.",
            today="2026-12-04",use_model=False)
        if cls.compiled["status"]!="admitted":raise AssertionError(cls.compiled["status"])

    def source(self,text,title=None,label="METHODS"):
        return {"event":"publication","name":"iniparib","date":"2011-01-05",
            "source_publication_date":"2011-01-05","source_is_primary":True,
            "source_title":title or "Study of metastatic triple-negative breast cancer",
            "source_abstract":text,
            "source_abstract_sections":[{"label":label,"nlm_category":label,"text":text}]}

    def verify(self,source):
        from semantic_predicates import verify_record_scope
        return verify_record_scope(source,self.compiled)

    def test_prior_excluded_and_negated_plus_regimen_fail_full_scope(self):
        cases=[
            "Patients who previously received iniparib plus gemcitabine and carboplatin were enrolled in this study of metastatic triple-negative breast cancer.",
            "Patients who received iniparib plus gemcitabine and carboplatin were excluded. Eligible patients had metastatic triple-negative breast cancer.",
            "Patients with metastatic triple-negative breast cancer were not assigned to receive iniparib plus gemcitabine and carboplatin.",
            "Exclusion criteria:\nPatients with metastatic triple-negative breast cancer received iniparib plus gemcitabine and carboplatin.",
        ]
        for text in cases:
            with self.subTest(text=text):
                verdict=self.verify(self.source(text))
                self.assertFalse(verdict["passed"])
                regimen=next(v for v in verdict["checks"] if v["kind"]=="regimen_components")
                self.assertFalse(regimen["passed"]);self.assertTrue(regimen["held_evidence"])
                self.assertTrue(all(v.get("reason") for v in regimen["held_evidence"]))

    def test_negated_brain_metastases_do_not_negate_current_treatment(self):
        for restriction in ("without brain metastases","with no brain metastases"):
            for treatment in ("iniparib plus gemcitabine and carboplatin","gemcitabine and carboplatin with or without iniparib"):
                text="Patients with metastatic triple-negative breast cancer "+restriction+" were assigned to receive "+treatment+"."
                with self.subTest(restriction=restriction,treatment=treatment):
                    self.assertTrue(self.verify(self.source(text))["passed"])

    def test_explicit_combination_cannot_bridge_different_arms_in_full_scope(self):
        cases=[
            "We compared iniparib plus gemcitabine versus carboplatin in patients with metastatic triple-negative breast cancer.",
            "Patients with metastatic triple-negative breast cancer were assigned to iniparib plus gemcitabine or carboplatin in two separate arms.",
            "Patients with metastatic triple-negative breast cancer received iniparib plus gemcitabine in one arm and carboplatin in another arm.",
            "We compared iniparib combined with gemcitabine versus carboplatin in patients with metastatic triple-negative breast cancer.",
            "We compared iniparib and gemcitabine and carboplatin after anotherdrug plus placebo in patients with metastatic triple-negative breast cancer.",
        ]
        for text in cases:
            with self.subTest(text=text):
                verdict=self.verify(self.source(text));self.assertFalse(verdict["passed"])
                regimen=next(v for v in verdict["checks"] if v["kind"]=="regimen_components")
                self.assertFalse(regimen["passed"])
                self.assertTrue(any(v["reason"]=="requested_regimen_not_a_single_named_combination_chain" for v in regimen["held_evidence"]))

    def test_connected_current_combination_chain_passes_full_scope(self):
        for relation in ("plus","combined with","in combination with"):
            text="We compared iniparib "+relation+" gemcitabine and carboplatin in patients with metastatic triple-negative breast cancer."
            with self.subTest(relation=relation):self.assertTrue(self.verify(self.source(text))["passed"])

    def test_title_background_or_results_plus_mentions_cannot_supply_current_assignment(self):
        text="Patients with metastatic triple-negative breast cancer received iniparib plus gemcitabine and carboplatin."
        for label in ("BACKGROUND","RESULTS"):
            with self.subTest(label=label):self.assertFalse(self.verify(self.source(text,label=label))["passed"])
        title="Iniparib plus gemcitabine and carboplatin in metastatic triple-negative breast cancer"
        self.assertFalse(self.verify(self.source("Current treatment allocation is unavailable.",title=title))["passed"])


if __name__=="__main__":unittest.main()
