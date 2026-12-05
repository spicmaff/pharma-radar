"""Pinned ontology edges and saved public registry rows; no model/network calls.

Synthetic label probes test the admission rule only. Public snapshot replays
retain their source provenance and are not represented as a live search.
"""
from copy import deepcopy
import gzip
import hashlib
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import semantic_source_verification as verifier

ROOT = Path(__file__).parent


def snapshot(nct):
    path = ROOT / "fixtures" / "release_quantitative_v56" / (nct + ".json.gz")
    raw = gzip.decompress(path.read_bytes())
    row = json.loads(raw)
    row.update(nct=nct, source="ClinicalTrials.gov", url="https://clinicaltrials.gov/study/" + nct,
               source_snapshot_sha256=hashlib.sha256(raw).hexdigest(),
               source_snapshot_hash_kind="provided_decoded_snapshot_json_bytes")
    return row


def probe(**fields):
    return dict(source="synthetic admission-rule probe",
                url="https://example.invalid/synthetic-source",
                title="Synthetic rule test", **fields)


class SourceConceptVerification(unittest.TestCase):
    def test_pinned_descriptor_catalog_does_not_contain_olaparib(self):
        manifest = verifier.verification_manifest()
        self.assertEqual(manifest["ontology_version"], "2026")
        self.assertEqual(manifest["ontology_records"], 31110)
        _, _, terms, _ = verifier._index()
        self.assertNotIn("olaparib", terms)
        self.assertTrue(manifest["ontology_raw_sha256"])
        self.assertFalse(manifest["identity_decision"])

    def test_olaparib_name_alone_cannot_invent_missing_pharmacological_action(self):
        raw = snapshot("NCT01081951")
        row = {k: raw[k] for k in ("source", "url", "nct", "source_snapshot_sha256")}
        row["interventions"] = ["olaparib"]
        out = verifier.verify_source_concept(row, "mechanism", "PARP inhibition")
        self.assertFalse(out["passed"])
        self.assertEqual(out["status"], "unavailable")
        self.assertEqual(out["target_resolution"]["ontology_id"], "MESH:D000067856")
        self.assertEqual(out["examined_source_names"][0]["status"], "not_in_snapshot")

    def test_real_source_keyword_admits_parp_record_without_inventing_drug_identity(self):
        out = verifier.verify_source_concept(snapshot("NCT01081951"), "mechanism", "PARP inhibition")
        self.assertTrue(out["passed"])
        self.assertTrue(any(p["field"].startswith("protocolSection.conditionsModule.keywords")
                            and p["source_value"] == "PARP inhibitors" for p in out["proofs"]))
        self.assertTrue(all(p["basis"] == "explicit_source_concept" for p in out["proofs"]))
        self.assertFalse(out["experimental_product_attribution"])
        self.assertFalse(out["clinical_claim_admission"])

    def test_projected_registry_keywords_keep_exact_source_field(self):
        raw = snapshot("NCT01081951")
        row = {k: raw[k] for k in ("source", "url", "nct", "source_snapshot_sha256")}
        row["source_keywords"] = raw["protocolSection"]["conditionsModule"]["keywords"]
        row["interventions"] = ["olaparib"]
        out = verifier.verify_source_concept(row, "mechanism", "PARP inhibition")
        self.assertTrue(out["passed"])
        self.assertTrue(all(p["field"].startswith("source_keywords") for p in out["proofs"]))

    def test_real_snapshot_can_execute_an_actual_pinned_action_edge(self):
        out = verifier.verify_source_concept(snapshot("NCT01081951"),
                                             "pharmacological_class", "Antineoplastic Agents")
        edges = [p for p in out["proofs"] if p["basis"] == "exact_source_name_and_pinned_pharmacological_action"]
        self.assertTrue(edges)
        for proof in edges:
            self.assertEqual(proof["pharmacological_action"]["id"], "MESH:D000970")
            self.assertEqual(proof["ontology_raw_sha256"], out["manifest"]["ontology_raw_sha256"])
            self.assertIn("field", proof)
            self.assertFalse(proof["product_identity_or_form_equivalence"])

    def test_exact_pinned_class_membership_is_not_narrower_checkpoint_mechanism(self):
        row = probe(interventions=["Nivolumab"])
        broad = verifier.verify_source_concept(row, "pharmacological_class", "Immune Checkpoint Inhibitors")
        self.assertTrue(broad["passed"])
        self.assertTrue(any(p.get("ontology_subject_id") == "MESH:D000077594" for p in broad["proofs"]))
        for mechanism in ("PD-1 inhibition", "PD-L1 inhibition", "CTLA-4 inhibition"):
            precise = verifier.verify_source_concept(row, "mechanism", mechanism)
            self.assertFalse(precise["passed"])
            self.assertIn("precise_mechanism_not_in_reviewed_action_map", precise["diagnostics"])

    def test_explicit_precise_mechanism_is_preserved(self):
        out = verifier.verify_source_concept(probe(interventions=["Nivolumab"],
               source_keywords=["PD-1 inhibitor"]), "mechanism", "PD-1 inhibition")
        self.assertTrue(out["passed"])
        self.assertTrue(all(p["basis"] == "explicit_source_concept" for p in out["proofs"]))
        self.assertFalse(verifier.verify_source_concept(probe(interventions=["Nivolumab"],
               source_keywords=["PD-1 inhibitor"]), "mechanism", "PD-L1 inhibition")["passed"])

    def test_no_substring_identity_transfer_from_antibody_to_adc(self):
        out = verifier.verify_source_concept(probe(interventions=["trastuzumab deruxtecan"]),
               "pharmacological_class", "Antineoplastic Agents, Immunological")
        self.assertFalse(any(p.get("ontology_subject_id") == "MESH:D000068878" for p in out["proofs"]))

    def test_composite_name_is_not_split_to_make_membership(self):
        out = verifier.verify_source_concept(probe(interventions=["Nivolumab / Placebo"]),
               "pharmacological_class", "Immune Checkpoint Inhibitors")
        self.assertFalse(out["passed"])

    def test_true_pinned_entry_term_synonym_keeps_both_spellings(self):
        out = verifier.verify_source_concept(probe(interventions=["Lipitor"]),
               "pharmacological_class", "Statins")
        proof = next(p for p in out["proofs"] if p["basis"] == "exact_source_name_and_pinned_pharmacological_action")
        self.assertEqual(proof["exact_source_name"], "Lipitor")
        self.assertEqual(proof["ontology_subject_label"], "Atorvastatin")
        self.assertEqual(proof["pharmacological_action"]["id"], "MESH:D019161")

    def test_eligibility_exclusion_is_not_an_intervention_mechanism(self):
        # This real trial's exclusion criteria mention prior PARP inhibitors.
        # Its olaparib is absent in descriptor-only MeSH and must remain unresolved.
        out = verifier.verify_source_concept(snapshot("NCT02032823"), "mechanism", "PARP inhibition")
        self.assertFalse(out["passed"])
        self.assertFalse(any("eligibility" in p["field"] for p in out["proofs"]))

    def test_negated_or_previous_exposure_title_does_not_prove_current_mechanism(self):
        for title in ("Study without PARP inhibitors", "Patients previously treated with PARP inhibitors",
                      "Non-PARP inhibitors"):
            row = probe(interventions=["unlisted"])
            row["title"] = title
            self.assertFalse(verifier.verify_source_concept(row, "mechanism", "PARP inhibition")["passed"], title)

    def test_missing_source_and_mismatched_protocol_are_explicit_abstentions(self):
        self.assertFalse(verifier.verify_source_concept({"interventions": ["Nivolumab"]},
                          "pharmacological_class", "Immune Checkpoint Inhibitors")["passed"])
        row = snapshot("NCT01081951")
        row["nct"] = "NCT02032823"
        out = verifier.verify_source_concept(row, "mechanism", "PARP inhibition")
        self.assertFalse(out["passed"])
        self.assertIn("protocol_identifier_conflict", out["diagnostics"])

    def test_no_models_no_network_stable_provenance_and_no_input_mutation(self):
        row = snapshot("NCT01081951")
        before = deepcopy(row)
        with patch("socket.socket.connect", side_effect=AssertionError("network forbidden")):
            first = verifier.verify_source_concept(row, "mechanism", "PARP inhibition")
            second = verifier.verify_source_concept(row, "mechanism", "PARP inhibition")
        self.assertEqual(row, before)
        self.assertEqual(first, second)
        self.assertEqual(first["receipt"]["model_calls"], 0)
        self.assertEqual(first["receipt"]["external_requests"], 0)
        self.assertEqual(first["source"]["source_snapshot_sha256"], row["source_snapshot_sha256"])
        self.assertTrue(first["source"]["record_hash_is_not_original_http_bytes"])
        self.assertFalse(first["effect_transfer_allowed"])


def public_replay():
    out = []
    for nct, kind, label in [
        ("NCT01081951", "mechanism", "PARP inhibition"),
        ("NCT01081951", "pharmacological_class", "Antineoplastic Agents"),
        ("NCT02032823", "mechanism", "PARP inhibition"),
    ]:
        out.append({"nct": nct, "verdict": verifier.verify_source_concept(snapshot(nct), kind, label)})
    return {"schema": "semantic-source-replay/1",
            "evidence_class": "public_saved_source_and_pinned_ontology_replay_NOT_live_search",
            "results": out, "manifest": verifier.verification_manifest(),
            "model_calls": 0, "external_requests": 0}


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--receipt")
    args = parser.parse_args()
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(SourceConceptVerification)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if args.receipt:
        import sys
        from collections import Counter
        observed = Counter()
        previous = sys.getprofile()
        def observe(frame, event, arg):
            if event == "call" and Path(frame.f_code.co_filename).name == "semantic_source_verification.py":
                observed[frame.f_code.co_name] += 1
        sys.setprofile(observe)
        try:
            receipt = public_replay()
        finally:
            sys.setprofile(previous)
        receipt["observed_python_function_calls"] = dict(observed)
        receipt.update(tests=result.testsRun, failures=len(result.failures), errors=len(result.errors),
                       test_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
        Path(args.receipt).write_text(json.dumps(receipt, ensure_ascii=False, sort_keys=True, indent=2))
    raise SystemExit(0 if result.wasSuccessful() else 1)
