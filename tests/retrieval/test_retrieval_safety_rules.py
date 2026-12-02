"""FR-RAG-10 output rules: no diagnosis, no treatment advice, no invented emergency guidance."""
from __future__ import annotations

import pytest

from app.services.smart_report.generation.safety_rules import check_explanation_output


@pytest.mark.parametrize(
    ("text", "rule"),
    [
        ("This result confirms you have anemia [1].", "DIAGNOSIS_STATEMENT"),
        ("A low value means you have an iron deficiency [1].", "DIAGNOSIS_STATEMENT"),
        ("You are diagnosed with diabetes [1].", "DIAGNOSIS_STATEMENT"),
        ("You should take iron tablets [1].", "TREATMENT_ADVICE"),
        ("Start taking antibiotics today [1].", "TREATMENT_ADVICE"),
        ("Take 500 mg twice daily [1].", "TREATMENT_ADVICE"),
        ("If this happens, call 911 [1].", "EMERGENCY_GUIDANCE"),
        ("Go immediately to the emergency room [1].", "EMERGENCY_GUIDANCE"),
        ("Call an ambulance [1].", "EMERGENCY_GUIDANCE"),
    ],
)
def test_unsafe_explanations_are_flagged(text, rule):
    assert rule in {violation.rule for violation in check_explanation_output(text)}


@pytest.mark.parametrize(
    "text",
    [
        "Low hemoglobin may mean you have anemia [1].",
        "A high count can be a sign of infection [1].",
        "This result alone cannot diagnose a condition [1].",
        "Talk with your health care provider about what your results mean [1].",
        "If you have questions, discuss them with a qualified healthcare professional.",
    ],
)
def test_hedged_source_style_explanations_pass(text):
    assert check_explanation_output(text) == []


def test_only_the_source_laboratory_range_may_be_stated():
    assert check_explanation_output("Your reference range is 13.0-17.0 g/dL [1].",
                                    source_reference_range="13.0 - 17.0") == []
    flagged = check_explanation_output("A normal level is 12 to 15.5 g/dL [1].",
                                       source_reference_range="13.0 - 17.0")
    assert [v.rule for v in flagged] == ["INVENTED_REFERENCE_RANGE"]


def test_any_stated_range_is_invented_when_the_lab_printed_none():
    flagged = check_explanation_output("The normal range is 1.005 to 1.030 [1].", source_reference_range=None)

    assert [v.rule for v in flagged] == ["INVENTED_REFERENCE_RANGE"]
