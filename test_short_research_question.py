import unittest

from course_question import standard_course_question
from label_course import attach_query, standalone_procurement
from semantic_query import compile_query


class ShortResearchQuestion(unittest.TestCase):
    question = "Сколько флаконов Trodelvy потребуется пациенту весом 75 кг на четыре цикла лечения?"

    def test_plain_procurement_from_label_keeps_assumptions_and_original_source(self):
        compiled = compile_query(self.question, today="2026-12-05")
        self.assertEqual(compiled["status"], "admitted")
        record = {"semantic_query": compiled, "question": self.question}
        attach_query(record)
        note = record["physical_course_note"]
        self.assertIn("40 флаконов", note)
        self.assertIn("Расчёт предполагает", note)
        course = record["items"][0]["label_course"]
        self.assertEqual(course["source"]["revision"], "11/2024")
        self.assertTrue(course["source"]["passages"])
        self.assertEqual(course["planning_assumptions"]["origin"], "conditional_planning_scenario")
        self.assertIsNone(course["spec"]["price_rub_per_pack"])
        old = {"question": self.question, "semantic_query":compile_query(self.question,today="2023-01-01")}
        attach_query(old)
        self.assertNotIn("physical_course_note", old)

    def test_variants_and_ambiguous_or_modified_regimens(self):
        q = self.question.replace("Trodelvy","Другой препарат").replace("75 кг","60,5 кг").replace("четыре","2")
        self.assertEqual(standard_course_question(q, ["Другой препарат"]),("60.5",2))
        for bad in (self.question.replace("75 кг","70–75 кг"), self.question.replace("75 кг","75 или 80 кг"),
                    self.question.replace("четыре","2 или 4"),self.question.replace("лечения","лечения с редукцией дозы"),
                    self.question.replace("пациенту","пациентам"), self.question + " Одно введение пропущено."):
            self.assertIsNone(standard_course_question(bad, ["Trodelvy"]))
            c = compile_query(bad, today="2026-12-05")
            record = {"semantic_query":c,"question":bad}
            attach_query(record)
            self.assertNotIn("physical_course_note",record)

    def test_short_named_study_preserves_identity_and_requires_primary_evidence(self):
        q = "Какие результаты показал семаглутид в исследовании SELECT? Насколько он снижает риск сердечно-сосудистых осложнений?"
        compiled = compile_query(q, today="2026-12-05")
        self.assertEqual(compiled["status"], "admitted")
        self.assertEqual(compiled["retrieval"]["trial_names"], ["SELECT"])
        self.assertEqual(compiled["retrieval"]["products"], ["semaglutide"])
        self.assertIn("primary_sources", {o["kind"] for o in compiled["analysis"]["obligations"]})
        self.assertEqual(compile_query(q+" Только сигма-оговорка.",today="2026-12-05")["status"],"needs_clarification")

    def test_card_titles_are_copyable_and_source_route_is_scoped(self):
        title = "Сколько флаконов Trodelvy нужно на четыре цикла при массе 75 кг?"
        record = {"question": title, "semantic_query": compile_query(title,today="2026-12-05")}
        answer = standalone_procurement(record)
        self.assertEqual(answer["state"], "done")
        self.assertEqual(len(answer["items"]), 1)
        self.assertEqual(answer["items"][0]["source"], "FDA prescribing information")
        self.assertIn("40 флаконов",answer["summary"])
        self.assertIsNone(standalone_procurement(dict(record,parent="previous-question")))
        for question in (title + " С учётом редукции дозы.", title.replace("75 кг","70–75 кг")):
            self.assertIsNone(standalone_procurement({"question":question,"semantic_query":compile_query(question,today="2026-12-05")}))
        trial = compile_query("Что показал семаглутид в исследовании SELECT?",today="2026-12-05")
        self.assertEqual(trial["status"],"admitted")
        self.assertEqual(trial["retrieval"]["trial_names"],["SELECT"])
        self.assertIn("primary_sources",{o["kind"] for o in trial["analysis"]["obligations"]})

    def test_course_vial_units_follow_quantity(self):
        for weight, cycles, wording in (("10", "1", "2 флакона"), ("75", "4", "40 флаконов"), ("100", "1", "12 флаконов")):
            question = self.question.replace("75",weight).replace("четыре",cycles)
            record = {"question":question, "semantic_query":compile_query(question,today="2026-12-05")}
            self.assertIn("Потребуется "+wording+".", standalone_procurement(record)["summary"])
