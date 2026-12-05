"""Regression tests for the benchmark adapter reading the regular FULL card."""
import unittest
from unittest.mock import patch

from checks import quality_pair_candidate as candidate


def observed_answer(key, question, **sections):
    task = {"task_id": "sample", "study_id": "local", "candidate": "A", "questions": {key: question}}
    view = {"scope": "registry_group", "decision_eligible": False, "candidate_attribution": None, **sections}
    dossier = {"clinical": [{"nct": "local", "registry_observations": view}]}
    empty = {"task_id": "sample", "answers": {key: {"source": None, "value": None}}}
    with patch.object(candidate, "BASE_SERIALIZE", return_value=empty):
        return candidate.candidate_answers(task, dossier)["answers"][key]


class RegistryCardAdapterTest(unittest.TestCase):
    def test_exact_name_preserves_separate_groups_and_requires_unique_id(self):
        rows = [dict(title=name, group_id=gid, source_path=path, id_status="unique",
                     status="complete", affected=n, at_risk=20)
                for name, gid, path, n in [("A", "EG1", "x", 10), ("A-B", "EG2", "y", 12)]]
        answer = observed_answer("safety", "Группа A-B.", safety_groups=rows)
        self.assertEqual(answer, {"source": "y", "value": [12, 20]})
        rows[1]["id_status"] = "duplicate"
        self.assertIsNone(observed_answer("safety", "Группа A-B.", safety_groups=rows)["source"])

    def test_unresolved_pair_cannot_yield_an_interval_or_molecule_attribution(self):
        contrast = dict(group_ids=["OG2", "OG3"], pair_ids_resolved=True, interval_valid=True, measure="Ratio",
                        estimate=0.8, ci_low=0.7, ci_high=0.9, ci_pct=95, source_path="analysis")
        self.assertEqual(observed_answer("estimate", "OG2 / OG3.", contrasts=[contrast])["value"], [0.8, 0.7, 0.9])
        self.assertIsNone(observed_answer("estimate", "OG3 / OG2.", contrasts=[contrast])["value"])
        self.assertIsNone(observed_answer("scope", "OG2 / OG3.", contrasts=[contrast])["value"])
        contrast["pair_ids_resolved"] = False
        self.assertIsNone(observed_answer("estimate", "OG2 / OG3.", contrasts=[contrast])["source"])

    def test_source_field_and_enrollment_type_survive_without_inference(self):
        metadata = {"enrollment": {"value": [12, "ACTUAL"], "source_path": "enrollmentInfo"}}
        self.assertEqual(observed_answer("enrollment", "Набор?", metadata=metadata),
                         {"value": [12, "ACTUAL"], "source": "enrollmentInfo"})
        metadata["enrollment"]["source_path"] = None
        self.assertIsNone(observed_answer("enrollment", "Набор?", metadata=metadata)["value"])


if __name__ == "__main__":
    unittest.main()
