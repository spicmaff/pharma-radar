"""Regression checks for source-scoped arm labels, FDA actions and commercial inputs."""
import unittest

import clinical_arm_scope as arm
from commercial_context import missing_financial_inputs
from label_course import _scenario
from query_fda import _named_product_match


class SourceScopes(unittest.TestCase):
    def test_dose_alias_requires_an_unambiguous_assigned_arm_and_source_detail(self):
        own = dict(name="Exampledrug", role="EXPERIMENTAL", members=["exampledrug"], attribution="product")
        control = dict(name="Placebo", role="PLACEBO_COMPARATOR", members=["placebo"], attribution="other")
        scope = dict(schema=arm.SCHEMA, status="matched", arms=[own, control])
        groups = {"a": "Exam 12 mg", "b": "Placebo"}
        details = {"a": "Exampledrug 12 mg tablets administered orally once daily"}
        self.assertIs(arm.group_arms(groups, scope, details)["a"], own)
        self.assertNotIn("a", arm.group_arms(groups, scope))
        other = dict(own, name="Exampledrug low dose")
        self.assertNotIn("a", arm.group_arms(groups, dict(scope, arms=[own, other, control]), details))
        self.assertNotIn("a", arm.group_arms(groups, scope, {"a": details["a"].replace("12", "6")}))

    def test_regulatory_suffix_is_only_a_named_bla_search(self):
        self.assertTrue(_named_product_match("samplemab", "Samplemab-abcd", "Sample", "BLA"))
        self.assertFalse(_named_product_match("samplemab", "Samplemab-abcd", "Sample", "NDA"))
        self.assertFalse(_named_product_match("samplemab", "Other; Samplemab-abcd", "Sample", "BLA"))

    def test_course_needs_all_user_conditions_and_matching_schedule(self):
        q = ("Расход на одного пациента массой 61 кг за 3 полных 21-дневных цикла. "
             "Масса постоянна, дозы не снижаются, пропусков нет. Остатки не используются повторно и не делятся.")
        self.assertEqual(_scenario(q, 21), ("61", 3))
        self.assertIsNone(_scenario(q, 28))
        self.assertIsNone(_scenario(q.replace("пропусков нет", "пропущено одно введение"), 21))
        self.assertIsNone(_scenario(q.replace("61 кг", "61–70 кг"), 21))
        self.assertIsNone(_scenario(q.replace("61 кг", "61 кг или 70 кг"), 21))

    def test_incomplete_financial_inputs_have_no_imputed_values(self):
        question = "Оцени годовую выручку и NPV. Цена, доступная когорта, CAPEX/OPEX и ставка дисконтирования не заданы."
        gap = missing_financial_inputs(question)
        self.assertEqual(gap["metrics"], {"annual_revenue": None, "npv": None})
        self.assertEqual(set(gap["missing"]), {"net_price","eligible_population","capital_expenses","operating_expenses","discount_rate"})
        gap = missing_financial_inputs("Рассчитай выручку и NPV. Цена известна, ставка дисконтирования не задана.")
        self.assertEqual(gap["metrics"], {"npv": None})
        self.assertEqual([task["input"] for task in gap["collection_tasks"]], ["discount_rate"])
        self.assertNotIn("Собрать договорную цену", gap["summary"])
        self.assertIsNone(missing_financial_inputs("NPV при известных входах."))
