from app.services.result_validation.validator import validate_result_record


def record(value, ref="10-20", source=None):
    return {
        "semantic_values": {
            "result_value": value,
            "unit": "U/L",
            "reference_range": ref,
        },
        "source_values": source or {},
    }


def test_missing_value_is_absent_not_numeric_error():
    result = validate_result_record(record(None))
    assert result["validation"]["status"] == "ABSENT_RECORDED"
    assert result["validation"]["checks"]["result_absence"]["status"] == "ABSENT"
    assert result["validation"]["issues"] == []


def test_below_range_is_directional():
    result = validate_result_record(record("7"))
    assert result["validation"]["checks"]["range_comparison"]["status"] == "BELOW_RANGE"


def test_above_range_is_directional():
    result = validate_result_record(record("25"))
    assert result["validation"]["checks"]["range_comparison"]["status"] == "ABOVE_RANGE"


def test_within_range_is_preserved():
    result = validate_result_record(record("15"))
    assert result["validation"]["checks"]["range_comparison"]["status"] == "WITHIN_INTERVAL"


def test_source_flags_are_not_overwritten_and_conflict_is_detected():
    result = validate_result_record(record(
        "25", source={"CF_SPTEST": "NO", "LF_Abflag": True}
    ))
    checks = result["validation"]["checks"]
    assert checks["source_abnormal_flags"]["text_value"] == "NO"
    assert checks["source_abnormal_flags"]["boolean_value"] is True
    warning_codes = {item["code"] for item in result["validation"]["warnings"]}
    assert "SOURCE_FLAG_REPRESENTATIONS_CONFLICT" in warning_codes
    assert result["validation"]["issues"] == []
