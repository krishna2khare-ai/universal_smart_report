import json
import tempfile
import unittest
import uuid
from pathlib import Path

from app.services.unified_extraction.adapter import (
    build_unified_extraction,
    save_unified_extraction,
    _classify_page_content,
)

from scripts.build_unified_extraction import get_word_count

from app.services.unified_extraction.adapter import (
    build_unified_extraction,
    save_unified_extraction,
)


class UnifiedExtractionAdapterTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.document_id = str(uuid.uuid4())
        self.document_dir = self.root / self.document_id
        self.document_dir.mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def write_manifest(self, pages):
        (self.document_dir / "page_manifest.json").write_text(
            json.dumps({
                "document_id": self.document_id,
                "original_filename": "synthetic-report.pdf",
                "original_document_type": "MIXED_PDF",
                "pages": pages,
            }), encoding="utf-8"
        )

    def test_digital_page_text_is_normalised(self):
        self.write_manifest([{
            "page_number": 1, "page_type": "DIGITAL_TEXT", "ocr_required": False
        }])
        folder = self.document_dir / "extracted_text"
        folder.mkdir()
        (folder / "page_001.txt").write_text("Hemoglobin 13.2 g/dL\nWBC 6500 /uL", encoding="utf-8")

        result = build_unified_extraction(self.document_id, self.root)
        page = result["pages"][0]
        self.assertEqual(result["extraction_status"], "COMPLETED")
        self.assertEqual(page["extraction_method"], "PYMUPDF")
        self.assertIn("Hemoglobin", page["text"])
        self.assertEqual(len(page["lines"]), 2)

    def test_ocr_json_preserves_confidence_and_bbox(self):
        self.write_manifest([{
            "page_number": 1, "page_type": "POTENTIALLY_SCANNED", "ocr_required": True
        }])
        folder = self.document_dir / "ocr" / "json"
        folder.mkdir(parents=True)
        (folder / "page_001.json").write_text(json.dumps({
            "lines": [{
                "text": "Hb 12.4 g/dL", "confidence": 0.92,
                "confidence_status": "ACCEPTED", "bounding_box": [[0, 0], [1, 0], [1, 1], [0, 1]]
            }, {
                "text": "Platelets 1.5 lakh", "confidence": 0.31,
                "confidence_status": "LOW_CONFIDENCE", "bounding_box": None
            }]
        }), encoding="utf-8")

        result = build_unified_extraction(self.document_id, self.root)
        page = result["pages"][0]
        self.assertEqual(page["extraction_method"], "RAPIDOCR")
        self.assertEqual(page["confidence_status"], "REVIEW_REQUIRED")
        self.assertAlmostEqual(page["confidence"], 0.615)
        self.assertEqual(page["lines"][0]["bounding_box"][0], [0, 0])
        self.assertIn("1 OCR line(s)", page["warnings"][0])

    def test_missing_ocr_output_is_not_marked_complete(self):
        self.write_manifest([{
            "page_number": 1, "page_type": "IMAGE", "ocr_required": True
        }])
        result = build_unified_extraction(self.document_id, self.root)
        self.assertEqual(result["extraction_status"], "INCOMPLETE")
        self.assertEqual(result["pages"][0]["status"], "OCR_NOT_RUN")

    def test_text_fallback_requires_review(self):
        self.write_manifest([{
            "page_number": 1, "page_type": "IMAGE", "ocr_required": True
        }])
        folder = self.document_dir / "ocr" / "text"
        folder.mkdir(parents=True)
        (folder / "page_001.txt").write_text("Glucose 105 mg/dL", encoding="utf-8")
        result = build_unified_extraction(self.document_id, self.root)
        page = result["pages"][0]
        self.assertEqual(page["status"], "EXTRACTED_WITHOUT_CONFIDENCE")
        self.assertEqual(page["confidence_status"], "REVIEW_REQUIRED")

    def test_save_writes_output_without_modifying_manifest(self):
        self.write_manifest([{
            "page_number": 1, "page_type": "DIGITAL_TEXT", "ocr_required": False
        }])
        folder = self.document_dir / "extracted_text"
        folder.mkdir()
        (folder / "page_001.txt").write_text("Report content", encoding="utf-8")
        manifest_before = (self.document_dir / "page_manifest.json").read_bytes()
        result = save_unified_extraction(self.document_id, self.root)
        self.assertTrue((self.document_dir / "unified_extraction.json").is_file())
        self.assertEqual((self.document_dir / "page_manifest.json").read_bytes(), manifest_before)
        self.assertEqual(result["extraction_status"], "COMPLETED")

    def test_invalid_document_id_rejected(self):
        with self.assertRaises(ValueError):
            build_unified_extraction("../../etc/passwd", self.root)
            
    
    def test_ocr_word_count_uses_recognised_lines(self):
        page = {
            "layout": {},
            "lines": [
                {"text": "Hemoglobin 13.2 g/dL"},
                {"text": "WBC 7400 cells/uL"},
            ],
        }
        self.assertEqual(get_word_count(page), 6)

    def test_digital_word_count_uses_layout_words(self):
        page = {
            "layout": {
                "words": [
                    {"text": "Hemoglobin"},
                    {"text": "13.2"},
                    {"text": "g/dL"},
                ]
            },
            "lines": [
                {"text": "Hemoglobin 13.2 g/dL extra words"}
            ],
        }
        self.assertEqual(get_word_count(page), 3)

    def test_biochemistry_page_classification(self):
        text = (
            "BIOCHEMISTRY\n"
            "Fasting Blood Glucose 92 mg/dL\n"
            "Urea 24 mg/dL\n"
            "Creatinine 0.8 mg/dL\n"
            "Total Cholesterol 178 mg/dL"
        )
        self.assertEqual(
            _classify_page_content(text),
            "CLINICAL_RESULTS",
        )

    def test_mixed_document_uses_both_extraction_methods(self):
        self.write_manifest([
            {
                "page_number": 1,
                "page_type": "DIGITAL_TEXT",
                "ocr_required": False,
            },
            {
                "page_number": 2,
                "page_type": "POTENTIALLY_SCANNED",
                "ocr_required": True,
            },
        ])

        digital_folder = self.document_dir / "extracted_text"
        digital_folder.mkdir()
        (digital_folder / "page_001.txt").write_text(
            "Hemoglobin 13.2 g/dL",
            encoding="utf-8",
        )

        layout_folder = self.document_dir / "layout"
        layout_folder.mkdir()
        (layout_folder / "page_001.json").write_text(
            json.dumps({
                "words": [
                    {"text": "Hemoglobin"},
                    {"text": "13.2"},
                    {"text": "g/dL"},
                ]
            }),
            encoding="utf-8",
        )

        ocr_folder = self.document_dir / "ocr" / "json"
        ocr_folder.mkdir(parents=True)
        (ocr_folder / "page_002.json").write_text(
            json.dumps({
                "lines": [{
                    "text": "Fasting Blood Glucose 92 mg/dL",
                    "confidence": 0.95,
                    "confidence_status": "ACCEPTED",
                    "bounding_box": [
                        [0, 0], [100, 0], [100, 20], [0, 20]
                    ],
                }]
            }),
            encoding="utf-8",
        )

        result = build_unified_extraction(
            self.document_id,
            self.root,
        )

        self.assertEqual(result["extraction_status"], "COMPLETED")
        self.assertEqual(len(result["pages"]), 2)

        digital_page, scanned_page = result["pages"]

        self.assertEqual(digital_page["extraction_method"], "PYMUPDF")
        self.assertEqual(scanned_page["extraction_method"], "RAPIDOCR")

        self.assertEqual(
            scanned_page["lines"][0]["confidence"],
            0.95,
        )
        self.assertIsNotNone(
            scanned_page["lines"][0]["bounding_box"]
        )

        self.assertEqual(
            _classify_page_content(scanned_page["text"]),
            "CLINICAL_RESULTS",
        )



if __name__ == "__main__":
    unittest.main()
