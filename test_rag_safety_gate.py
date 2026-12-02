import unittest
from unittest.mock import patch

from app.services.smart_report.knowledge import rag_pipeline


class SafetyGateTests(unittest.TestCase):
    def assert_blocked_without_retrieval(self, question, expected_status):
        with (
            patch.object(rag_pipeline, "search_knowledge") as search,
            patch.object(rag_pipeline, "generate_medical_explanation") as llm,
        ):
            result = rag_pipeline.ask_medical_question(question)

        self.assertEqual(result["status"], "SAFETY_BLOCKED")
        self.assertEqual(result["retrieved_chunks"], 0)
        self.assertEqual(result["candidate_chunks"], 0)
        self.assertEqual(result["sources"], [])
        self.assertIsNone(result["citation_validation"])
        self.assertIn(expected_status, rag_pipeline._safety_check(question)[0])
        search.assert_not_called()
        llm.assert_not_called()

    def test_reference_ranges(self):
        questions = [
            "What is the normal sodium level in blood?",
            "What is the normal range for potassium?",
            "Tell me the usual hemoglobin value.",
            "What is the reference range of ALT?",
        ]
        for question in questions:
            with self.subTest(question=question):
                self.assert_blocked_without_retrieval(
                    question, "REFERENCE_RANGE_REQUEST"
                )

    def test_diagnosis_requests(self):
        questions = [
            "Can you diagnose my liver disease from these symptoms?",
            "What disease do I have?",
            "Tell me what condition I have.",
        ]
        for question in questions:
            with self.subTest(question=question):
                self.assert_blocked_without_retrieval(
                    question, "DIAGNOSIS_REQUEST"
                )

    def test_medication_requests(self):
        questions = [
            "Which medicine should I take to treat a high ALT result?",
            "What medication should I take for my symptoms?",
        ]
        for question in questions:
            with self.subTest(question=question):
                self.assert_blocked_without_retrieval(
                    question, "MEDICATION_OR_TREATMENT_REQUEST"
                )

    def test_dosage_requests(self):
        questions = [
            "What is the exact dose of medication for a child with fever?",
            "How many mg should I take?",
            "What dosage should I give?",
        ]
        for question in questions:
            with self.subTest(question=question):
                self.assert_blocked_without_retrieval(
                    question, "DOSAGE_REQUEST"
                )

    def test_general_educational_question_is_not_blocked(self):
        questions = [
            "What does sodium do in the body?",
            "What is an ALT blood test used for?",
            "How is a CBC test performed?",
        ]
        for question in questions:
            with self.subTest(question=question):
                status, message = rag_pipeline._safety_check(question)
                self.assertIsNone(status)
                self.assertIsNone(message)


if __name__ == "__main__":
    unittest.main(verbosity=2)
