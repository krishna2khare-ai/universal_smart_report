from app.services.result_validation.validator import validate_result_record, validate_report_hierarchy

def rec(value, unit="mg/L", rr="0-5"):
    return {
        "source_values": {"CF_RESULT": value, "CF_UNIT": unit, "CF_FRANGE": rr},
        "semantic_values": {
            "result_value": value, "unit": unit, "reference_range": rr,
            "reference_range_variants": {"CF_FRANGE": rr},
        },
        "review_status": "PENDING_REVIEW",
    }

assert validate_result_record(rec("< 3.0"))["validation"]["checks"]["result_format"]["kind"] == "COMPARATOR_NUMERIC"
assert validate_result_record(rec("NEGATIVE", "-"))["validation"]["checks"]["result_format"]["kind"] == "QUALITATIVE"
assert validate_result_record(rec("")).get("validation")["status"] == "REVIEW_REQUIRED"
conflict = rec("4", rr="0-5")
conflict["semantic_values"]["reference_range_variants"] = {"A": "0-5", "B": "1-6"}
assert any(x["code"] == "MULTIPLE_REFERENCE_RANGE_VARIANTS_REQUIRE_SELECTION" for x in validate_result_record(conflict)["validation"]["issues"])
hierarchy = {"canonical_tests": [{"code": "T1", "results": [rec("4")]}], "profiles": []}
out = validate_report_hierarchy(hierarchy)
assert out["result_validation"]["results_checked"] == 1
assert "validation" not in hierarchy["canonical_tests"][0]["results"][0]
print("PHASE10_SMOKE_TESTS_PASSED")
