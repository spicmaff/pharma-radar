"""Primary-publication controls for indexed mechanism and randomized study drug."""
import unittest
from test_publication_evidence_runtime import compiled, xml, snap
from publication_evidence_runtime import extract_publications

class IndexedTitleSubjects(unittest.TestCase):
    def extract(self, methods, **kwargs):
        data=('<ChemicalList><Chemical><NameOfSubstance>Protein X</NameOfSubstance></Chemical>'
              '<Chemical><NameOfSubstance>Examplemab</NameOfSubstance></Chemical></ChemicalList>')
        article=xml(title="Protein X activation with Examplemab in heart disease",
                    methods=methods,extra=data,**kwargs)
        return extract_publications([snap(article)], compiled(products=[],conditions=[],identifiers=["NCT12345678"]))

    def test_single_own_assignment_disambiguates_indexed_target(self):
        entry=self.extract("We randomly assigned 205 patients to receive Examplemab (using doses of 25 mg or 50 mg twice daily) or placebo, alongside standard care. NCT12345678.")["accepted"][0]
        record=entry["record"]
        self.assertEqual(record["name"],"Examplemab")
        proof=record["source_randomized_assignment_evidence"]
        self.assertIn("AbstractText[1]",proof["locator"])
        self.assertEqual(proof["quote"],"Examplemab")
        self.assertIn("or placebo",proof["assignment_quote"])

    def test_nonrandomized_combinations_prior_and_ambiguous_stay_held(self):
        for methods in ("Patients previously received Examplemab or placebo.",
                        "We randomly assigned patients to receive Examplemab (with Protein X) or placebo.",
                        "We randomly assigned patients to receive Examplemab plus Protein X or placebo.",
                        "We randomly assigned patients to receive Examplemab or Protein X.",
                        "We randomly assigned patients to receive Examplemab or placebo. We randomly assigned patients to receive Protein X or placebo.",
                        "We randomly assigned patients not to receive Examplemab or placebo."):
            with self.subTest(methods=methods):
                self.assertEqual(self.extract(methods+" NCT12345678.")["accepted"],[])

    def test_matching_nct_required(self):
        self.assertEqual(self.extract("We randomly assigned patients to receive Examplemab or placebo. NCT98765432.")["accepted"],[])
