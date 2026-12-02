import sys
import types

from app.services.result_validation.ucum_expression import normalise_source_unit
from app.services.result_validation.validator import validate_result_record


def _record(unit, value="5", low="1", high="10", source=None):
    return {
        "semantic_values": {
            "result_value": value, "unit": unit,
            "reference_range": f"{low}-{high}",
        },
        "source_values": source or {},
    }


def _install_fake_ucum(monkeypatch):
    module = types.ModuleType("app.services.result_validation.ucum_expression")
    def normalise(expression):
        return normalise_source_unit(expression)
    def validate(expression):
        return {"status": "VALID_UCUM_EXPRESSION", "validation_method": "TEST_STUB"}
    module.normalise_source_unit = normalise
    module.validate_ucum_expression = validate
    monkeypatch.setitem(sys.modules, module.__name__, module)


def test_all_six_source_unit_aliases_are_exact_and_traceable():
    expected = {
        "Seconds": "s",
        "millions/ul": "10*6/uL",
        "C/cmm": "1/mm3",
        "Lakh/cmm": "10*5/mm3",
        "gm/dl": "g/dL",
    }
    for source, normalized in expected.items():
        item = normalise_source_unit(source)
        assert item["normalized_value"] == normalized
        assert item["source_value"] == source
        assert item["normalization_status"] == "NORMALIZED_ALIAS"


def test_unknown_unit_is_not_fuzzily_mapped():
    item = normalise_source_unit("some-new-unit")
    assert item["normalized_value"] == "some-new-unit"
    assert item["normalization_status"] == "NOT_NEEDED_OR_NO_KNOWN_ALIAS"


def test_known_alias_is_validated_without_changing_result(monkeypatch):
    _install_fake_ucum(monkeypatch)
    result = validate_result_record(_record("gm/dl", value="5.9", low="6.6", high="8.3"), known_unit_codes=set())
    validation = result["validation"]
    unit = validation["checks"]["unit"]
    assert unit["status"] == "VALID_UCUM_EXPRESSION"
    assert unit["source_value"] == "gm/dl"
    assert unit["normalized_value"] == "g/dL"
    assert unit["numeric_value_converted"] is False
    assert validation["checks"]["range_comparison"]["status"] == "BELOW_RANGE"


def test_source_flag_conflict_becomes_warning_not_validation_issue():
    result = validate_result_record(_record(
        "mg/dl", value="161", low="70", high="140",
        source={"CF_SPTEST": "NO", "LF_Abflag": True},
    ), known_unit_codes=None)
    validation = result["validation"]
    assert validation["issues"] == []
    assert validation["warnings"][0]["code"] == "SOURCE_FLAG_REPRESENTATIONS_CONFLICT"
    assert validation["checks"]["source_abnormal_flags"]["text_value"] == "NO"
    assert validation["checks"]["source_abnormal_flags"]["boolean_value"] is True
    assert validation["checks"]["range_comparison"]["status"] == "ABOVE_RANGE"


def test_abnormal_range_is_not_suppressed_by_flag_warning():
    result = validate_result_record(_record(
        "mg/dl", value="161", low="70", high="140",
        source={"CF_SPTEST": "NO", "LF_Abflag": True},
    ), known_unit_codes=None)
    assert result["validation"]["checks"]["range_comparison"]["status"] == "ABOVE_RANGE"
    assert len(result["validation"]["warnings"]) == 1
