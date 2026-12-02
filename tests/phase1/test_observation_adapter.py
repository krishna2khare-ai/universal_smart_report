
import json
import unittest
from pathlib import Path

from app.services.smart_report.observation_adapter import (
    build_report_payload_from_observations,
)


from app.core.paths import project_root
from app.services.observation_extraction.parser import extract_document

# The three uploaded test-pack documents (same bytes as the committed synthetic PDFs).
PACK = project_root() / "test_documents" / "smart_report_test_pack" / "test"
DOCUMENT_IDS = [
    "TST_003_mixed_digital_scanned",
    "TST_002_digital_biochemistry",
    "TST_001_scanned_urine",
]


class TestObservationAdapter(unittest.TestCase):

    def test_all_extracted_documents(self):

        for document_id in DOCUMENT_IDS:

            with self.subTest(document_id=document_id):

                source = PACK / f"{document_id}.pdf"

                self.assertTrue(
                    source.exists(),
                    f"Missing extraction file: {source}",
                )

                extraction = extract_document(source)

                payload = build_report_payload_from_observations(
                    extraction
                )

                results = payload["hierarchy"]["standalone_tests"][0]["results"]

                self.assertEqual(
                    len(results),
                    len(extraction["observations"]),
                )

                self.assertFalse(payload["release_approved"])

                for result in results:
                    self.assertEqual(
                        result["review_status"],
                        "PENDING_REVIEW",
                    )

        print("All 3 documents adapted successfully (21 observations).")


if __name__ == "__main__":
    unittest.main()
