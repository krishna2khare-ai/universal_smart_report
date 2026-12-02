import sys
from pathlib import Path
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.chunk_medical_documents import chunk_document, parse_sections, clean_spacing, word_count


class ChunkerTests(unittest.TestCase):
    def test_sections_preserved(self):
        sections = parse_sections("## Intro\n\nText.\n\n## Results\n\nMore text.")
        self.assertEqual([x[0] for x in sections], ["Intro", "Results"])

    def test_list_items_preserved(self):
        content = "## Symptoms\n\nSymptoms include:\n\n- First symptom\n\n- Second symptom\n\n- Third symptom"
        doc = {"title": "Example", "content": content}
        chunks = chunk_document(doc, target_words=4, max_words=20)
        combined = "\n".join(c["content"] for c in chunks)
        for item in ["First symptom", "Second symptom", "Third symptom"]:
            self.assertIn(item, combined)

    def test_references_excluded(self):
        doc = {"title": "Example", "content": "## Body\n\nUseful text.\n\n## References\n\nReference text."}
        chunks = chunk_document(doc)
        combined = "\n".join(c["content"] for c in chunks)
        self.assertIn("Useful text", combined)
        self.assertNotIn("Reference text", combined)

    def test_spacing_cleanup(self):
        self.assertEqual(clean_spacing("hormones , and cortisol levels ."), "hormones, and cortisol levels.")

    def test_apostrophe_spacing_cleanup(self):
        self.assertEqual(clean_spacing("baby 's body's response"), "baby's body's response")

    def test_parenthesis_spacing_cleanup(self):
        self.assertEqual(clean_spacing("arrhythmia ) and ( TB meningitis )"), "arrhythmia) and (TB meningitis)")

    def test_us_abbreviation_cleanup(self):
        self.assertEqual(clean_spacing("U. S. screening"), "U.S. screening")

    def test_word_count_is_recalculated_after_cleanup(self):
        doc = {"title": "Example", "content": "## Symptoms\n\nBaby 's symptoms include fever ."}
        chunks = chunk_document(doc)
        self.assertEqual(chunks[0]["word_count"], word_count(chunks[0]["content"]))


if __name__ == "__main__":
    unittest.main()
