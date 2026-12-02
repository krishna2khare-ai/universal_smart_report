from app.services.patient_retrieval.retriever import _choose_order_objects
from app.services.patient_retrieval.result_hierarchy_integrator import (
    _resolve_profile_from_order_context,
)


def col(name, *roles):
    return {
        "column_name": name,
        "candidate_roles": [
            {"role": role, "confidence": 0.95} for role in roles
        ],
    }


def order_obj(name, role_conf=0.9):
    return {
        "schema": "dbo",
        "name": name,
        "candidate_roles": [{"role": "order", "confidence": role_conf}],
        "column_profiles": [
            col("NF_PID", "patient_identifier"),
            col("NF_NEXTNO", "order_identifier"),
            col("CF_TESTCODE", "test_code"),
        ],
        "quality_signals": {},
    }


def record(semantic):
    return {"semantic_values": semantic, "source_values": {}}


def test_multiple_order_context_candidates_are_retained():
    objects = [
        order_obj("PATIENT_DETAIL", 0.86),
        order_obj("ORDER_VIEW", 0.80),
    ]
    selected = _choose_order_objects(objects, max_candidates=12)
    assert [item[0]["name"] for item in selected] == [
        "PATIENT_DETAIL", "ORDER_VIEW"
    ]


def test_alp_attaches_to_unique_liver_profile_by_exact_order_match():
    profile = {"3470": {"code": "3470", "name": "LIVER PROFILE (LFT)- I"}}
    patient = record({"patient_identifier": "1010000240"})
    result = record({
        "patient_identifier": "1010000240",
        "test_code": "347010",
        "test_name": "ALP, Alkaline Phosphatase (Serum, IFCC)",
        "result_value": "87",
        "unit": "U/L",
        "order_identifier_variants": {"NF_ORNO": 278, "NF_ORNO1": 10},
    })
    detail_profile_row = record({
        "patient_identifier": "1010000240",
        "test_code": "3470",
        "test_name": "LIVER PROFILE (LFT)- I",
        "result_value": None,
        "order_identifier_variants": {"NF_NEXTNO": 10},
    })
    resolved, evidence = _resolve_profile_from_order_context(
        result,
        {"patient": patient, "order_records": [detail_profile_row]},
        profile,
    )
    assert resolved == profile["3470"]
    assert evidence["reason"] == "PATIENT_AND_ORDER_CONTEXT_MATCHED"
    assert evidence["profile_code"] == "3470"


def test_wrong_patient_does_not_attach():
    profile = {"3470": {"code": "3470", "name": "LIVER PROFILE (LFT)- I"}}
    result = record({
        "patient_identifier": "1010000240",
        "test_code": "347010",
        "order_identifier_variants": {"NF_ORNO1": 10},
    })
    wrong_patient_order = record({
        "patient_identifier": "1010000241",
        "test_code": "3470",
        "result_value": None,
        "order_identifier_variants": {"NF_NEXTNO": 10},
    })
    resolved, evidence = _resolve_profile_from_order_context(
        result,
        {
            "patient": record({"patient_identifier": "1010000240"}),
            "order_records": [wrong_patient_order],
        },
        profile,
    )
    assert resolved is None
    assert evidence["reason"] == "NO_MATCHING_PATIENT_ORDER_PROFILE"


def test_ambiguous_profiles_do_not_attach():
    profiles = {
        "3470": {"code": "3470", "name": "LIVER PROFILE"},
        "3480": {"code": "3480", "name": "OTHER PROFILE"},
    }
    result = record({
        "patient_identifier": "1010000240",
        "test_code": "347010",
        "order_identifier_variants": {"NF_ORNO1": 10},
    })
    order_rows = [
        record({
            "patient_identifier": "1010000240",
            "test_code": code,
            "result_value": None,
            "order_identifier_variants": {"NF_NEXTNO": 10},
        })
        for code in ("3470", "3480")
    ]
    resolved, evidence = _resolve_profile_from_order_context(
        result,
        {
            "patient": record({"patient_identifier": "1010000240"}),
            "order_records": order_rows,
        },
        profiles,
    )
    assert resolved is None
    assert evidence["reason"] == "AMBIGUOUS_PROFILE_ASSOCIATION"
