import json
import tempfile
import unittest
from pathlib import Path

import pymupdf

from app.services.ingestion.page_processor import (
    process_digital_page,
    _classify_page_content,
)


class CoordinateAwareIngestionTests(unittest.TestCase):
    def test_digital_page_writes_word_line_and_span_coordinates(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)
            pdf = pymupdf.open()
            page = pdf.new_page(width=612, height=792)
            page.insert_text((50, 100), "Hemoglobin")
            page.insert_text((250, 100), "13.2")
            process_digital_page(page, 1, output)
            pdf.close()

            layout_path = output / "layout" / "page_001.json"
            self.assertTrue(layout_path.is_file())
            layout = json.loads(layout_path.read_text(encoding="utf-8"))
            self.assertGreaterEqual(len(layout["words"]), 2)
            self.assertTrue(layout["words"][0]["bbox"])
            self.assertTrue(layout["lines"])
            self.assertTrue(layout["spans"])
            self.assertEqual(
                layout["coordinate_system"],
                "PDF_POINTS_TOP_LEFT_ORIGIN",
            )

    def test_page_content_classification(self):
        self.assertEqual(
            _classify_page_content("CBC Haemogram: Haemoglobin 13.2"),
            "CLINICAL_RESULTS",
        )
        self.assertEqual(
            _classify_page_content("Verified & Certified By Consultant Pathologist"),
            "ADMINISTRATIVE",
        )
        self.assertEqual(
            _classify_page_content("Patient Name Age / Gender Registered Date"),
            "HEADER_ONLY",
        )
        self.assertEqual(_classify_page_content("   "), "EMPTY")


if __name__ == "__main__":
    unittest.main()
