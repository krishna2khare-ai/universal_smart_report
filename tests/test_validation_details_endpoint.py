from app.api.reports import _collect_validation_details


def test_collects_issue_codes_and_source_defined_results():
    payload = {
        "report_status": "DRAFT_PENDING_REVIEW",
        "hierarchy": {
            "result_validation": {"results_checked": 2, "issues_found": 2},
            "canonical_tests": [{
                "code": "347001", "name": "Total Protein",
                "results": [{
                    "integration_identity": "r1",
                    "semantic_values": {
                        "test_code": "347001", "test_name": "Total Protein",
                        "result_value": "5.9", "unit": "gm/dl",
                    },
                    "validation": {
                        "status": "REVIEW_REQUIRED",
                        "checks": {"range_comparison": {"status": "BELOW_RANGE"}},
                        "issues": [{"code": "SOURCE_BOOLEAN_FLAG_RANGE_MISMATCH", "severity": "REVIEW"}],
                    },
                }],
            }],
            "profiles": [{
                "code": "3470", "name": "LIVER PROFILE (LFT)-I",
                "tests": [],
                "source_defined_tests": [{
                    "code": "347010", "name": "ALP",
                    "results": [{
                        "integration_identity": "r2",
                        "semantic_values": {
                            "test_code": "347010", "test_name": "ALP",
                            "result_value": "87", "unit": "U/L",
                        },
                        "validation": {
                            "status": "CHECKS_COMPLETED",
                            "checks": {"range_comparison": {"status": "WITHIN_INTERVAL"}},
                            "issues": [],
                        },
                    }],
                }],
            }],
        },
    }
    result = _collect_validation_details(payload)
    assert result["results_returned"] == 2
    assert result["issue_records_returned"] == 1
    assert result["issues"][0]["test_code"] == "347001"
    assert result["results"][1]["test_code"] == "347010"
    assert result["results"][1]["profile"]["code"] == "3470"
