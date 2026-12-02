
import json
import unittest
from pathlib import Path

from app.services.smart_report.observation_adapter import (
    build_report_payload_from_observations,
)

from app.services.result_validation.validator import (
    validate_report_hierarchy,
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


class TestSmartReportValidation(unittest.TestCase):

    def test_validate_all_extracted_documents(self):

        total_results = 0

        for document_id in DOCUMENT_IDS:

            with self.subTest(document_id=document_id):

                source = PACK / f"{document_id}.pdf"

                extraction = extract_document(source)

                payload = build_report_payload_from_observations(
                    extraction
                )

                validated_hierarchy = validate_report_hierarchy(
                    payload["hierarchy"],
                    patient_metadata=payload["patient_metadata"],
                )

                results = (
                    validated_hierarchy["standalone_tests"][0]["results"]
                )

                summary = validated_hierarchy["result_validation"]

                self.assertEqual(
                    summary["results_checked"],
                    len(extraction["observations"]),
                )

                self.assertEqual(
                    len(results),
                    len(extraction["observations"]),
                )

                for result in results:
                    self.assertIn("validation", result)
                    self.assertIn(
                        "checks",
                        result["validation"],
                    )
                    self.assertEqual(
                        result["review_status"],
                        "PENDING_REVIEW",
                    )

                self.assertFalse(
                    validated_hierarchy["result_validation"][
                        "release_approved"
                    ]
                )

                total_results += len(results)

                print(
                    f"{document_id}: "
                    f"{summary['results_checked']} results validated; "
                    f"{summary['issues_found']} issues."
                )

        self.assertEqual(total_results, 21)

        print("All 21 observations passed through result validation.")


if __name__ == "__main__":
    unittest.main()
