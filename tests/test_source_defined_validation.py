from app.services.result_validation.validator import validate_report_hierarchy


def _result(code, value, unit="U/L"):
    return {
        "integration_identity": f"source-row-{code}",
        "semantic_values": {
            "test_code": code,
            "result_value": value,
            "unit": unit,
            "reference_range": "30-120",
        },
        "source_values": {"CF_TESTCODE": code, "CF_RESULT": value, "CF_UNIT": unit},
    }


def test_source_defined_profile_results_are_validated_and_counted():
    ordinary = [_result(f"34700{i}", "10") for i in range(1, 35)]
    alp = _result("347010", "87")
    hierarchy = {
        "canonical_tests": [{"code": "347001", "results": ordinary[:1]}],
        "canonical_subtests": [],
        "standalone_tests": [],
        "profiles": [{
            "code": "3470",
            "tests": [],
            "source_defined_tests": [{
                "code": "347010",
                "name": "ALP, Alkaline Phosphatase (Serum, IFCC)",
                "results": [alp],
            }],
        }],
    }
    # Put the remaining 33 ordinary results under canonical nodes.
    hierarchy["canonical_tests"].extend(
        {"code": str(i), "results": [record]}
        for i, record in enumerate(ordinary[1:], start=2)
    )

    validated = validate_report_hierarchy(hierarchy, known_unit_codes={"U/L"})
    summary = validated["result_validation"]

    assert summary["results_checked"] == 35
    assert summary["source_defined_results_checked"] == 1
    assert summary["results_review_required"] == 0
    source_result = validated["profiles"][0]["source_defined_tests"][0]["results"][0]
    assert source_result["validation"]["status"] == "CHECKS_COMPLETED"
    assert source_result["source_values"]["CF_RESULT"] == "87"


def test_duplicate_source_defined_presentation_is_deduplicated():
    shared = _result("347010", "87")
    hierarchy = {
        "canonical_tests": [],
        "canonical_subtests": [],
        "standalone_tests": [],
        "profiles": [{
            "code": "3470",
            "tests": [],
            "source_defined_tests": [
                {"code": "347010", "results": [shared]},
                {"code": "347010-copy", "results": [dict(shared)]},
            ],
        }],
    }
    validated = validate_report_hierarchy(hierarchy)
    assert validated["result_validation"]["results_checked"] == 1
    assert validated["result_validation"]["source_defined_results_checked"] == 1
