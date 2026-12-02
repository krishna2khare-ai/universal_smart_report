from app.services.patient_retrieval.result_hierarchy_integrator import integrate_patient_results
from app.services.schema_discovery.semantic_profiler import identify_column_roles


def test_nf_cid_is_case_identifier():
    assert "case_identifier" in identify_column_roles("NF_CID")


def test_alp_attaches_under_lft_by_exact_patient_and_cid():
    hierarchy = {
        "profiles": [{"code": "3470", "name": "LIVER PROFILE (LFT)- I", "tests": []}],
        "canonical_tests": [], "canonical_subtests": [],
        "standalone_tests": [], "review_required": [],
    }
    retrieval = {
        "found": True,
        "patient": {"semantic_values": {"patient_identifier": "1010000240"}},
        "results": [{
            "semantic_values": {
                "patient_identifier": "1010000240", "test_code": "347010",
                "test_name": "ALP, Alkaline Phosphatase (Serum, IFCC)",
                "result_value": "87", "unit": "U/L",
                "order_identifier_variants": {"NF_ORNO": "278", "NF_ORNO1": "10"},
                "case_identifier": "10", "case_identifier_variants": {"NF_CID": "10"},
            },
            "source_values": {"NF_PID": 1010000240, "CF_TESTCODE": 347010,
                "CF_TESTNAME": "ALP, Alkaline Phosphatase (Serum, IFCC)",
                "CF_RESULT": "87", "CF_UNIT": "U/L", "NF_ORNO": 278,
                "NF_ORNO1": 10, "NF_CID": 10},
        }],
        "order_records": [{
            "semantic_values": {
                "patient_identifier": "1010000240", "test_code": "3470",
                "test_name": "LIVER PROFILE (LFT)- I", "result_value": None,
                "order_identifier_variants": {"NF_NEXTNO": "0"},
                "case_identifier": "10", "case_identifier_variants": {"NF_CID": "10"},
            },
            "source_values": {"NF_PID": 1010000240, "CF_TESTCODE": 3470,
                "CF_TESTNAME": "LIVER PROFILE (LFT)- I", "NF_NEXTNO": 0, "NF_CID": 10},
        }],
    }
    result = integrate_patient_results(hierarchy, retrieval)
    lft = result["profiles"][0]
    assert len(lft["source_defined_tests"]) == 1
    alp = lft["source_defined_tests"][0]
    assert alp["code"] == "347010"
    assert alp["results"][0]["semantic_values"]["result_value"] == "87"
    assert result["result_integration"]["results_unmatched"] == 0


def test_wrong_patient_does_not_attach():
    hierarchy = {"profiles": [{"code": "3470", "name": "LFT", "tests": []}],
                 "canonical_tests": [], "canonical_subtests": [],
                 "standalone_tests": [], "review_required": []}
    retrieval = {
        "found": True,
        "patient": {"semantic_values": {"patient_identifier": "1010000240"}},
        "results": [{"semantic_values": {"patient_identifier": "1010000240", "test_code": "347010",
                    "test_name": "ALP", "result_value": "87", "unit": "U/L",
                    "case_identifier": "10", "case_identifier_variants": {"NF_CID": "10"}}}],
        "order_records": [{"semantic_values": {"patient_identifier": "OTHER", "test_code": "3470",
                         "test_name": "LFT", "result_value": None,
                         "case_identifier": "10", "case_identifier_variants": {"NF_CID": "10"}}}],
    }
    result = integrate_patient_results(hierarchy, retrieval)
    assert result["result_integration"]["results_unmatched"] == 1
    assert not result["profiles"][0].get("source_defined_tests")



def test_source_hierarchy_hint_disambiguates_same_case_profiles():
    from app.services.catalogue_adapters.sqlserver_catalogue_adapter import (
        annotate_result_profile_hints,
    )

    hierarchy = {
        "profiles": [
            {"code": "2476", "name": "PT Profile", "tests": []},
            {"code": "3068", "name": "CBC", "tests": []},
            {"code": "3222", "name": "Electrolytes", "tests": []},
            {"code": "3470", "name": "LIVER PROFILE (LFT)- I", "tests": []},
        ],
        "canonical_tests": [], "canonical_subtests": [],
        "standalone_tests": [], "review_required": [],
    }
    result_record = {
        "semantic_values": {
            "patient_identifier": "1010000240",
            "test_code": "347010",
            "test_name": "ALP, Alkaline Phosphatase (Serum, IFCC)",
            "result_value": "87", "unit": "U/L",
            "order_identifier_variants": {"NF_ORNO": "278", "NF_ORNO1": "10"},
            "case_identifier": "10",
            "case_identifier_variants": {"NF_CID": "10"},
        },
        "source_values": {"NF_PID": 1010000240, "CF_TESTCODE": 347010,
                          "CF_RESULT": "87", "CF_UNIT": "U/L", "NF_CID": 10},
    }
    order_records = []
    for code, name in [
        ("2476", "PT Profile"), ("3068", "CBC"),
        ("3222", "Serum Electrolytes"), ("3470", "LIVER PROFILE (LFT)- I")
    ]:
        order_records.append({
            "semantic_values": {
                "patient_identifier": "1010000240", "test_code": code,
                "test_name": name, "result_value": None,
                "case_identifier": "10",
                "case_identifier_variants": {"NF_CID": "10"},
            },
            "source_values": {"NF_PID": 1010000240, "CF_TESTCODE": int(code),
                              "CF_TESTNAME": name, "NF_CID": 10},
        })
    retrieval = {
        "found": True,
        "patient": {"semantic_values": {"patient_identifier": "1010000240"}},
        "results": [result_record],
        "order_records": order_records,
    }
    annotate_result_profile_hints(
        retrieval,
        {item["code"] for item in hierarchy["profiles"]},
    )
    integrated = integrate_patient_results(hierarchy, retrieval)
    lft = next(p for p in integrated["profiles"] if p["code"] == "3470")
    assert len(lft["source_defined_tests"]) == 1
    assert lft["source_defined_tests"][0]["code"] == "347010"
    assert integrated["result_integration"]["results_unmatched"] == 0
    assert all(
        not p.get("source_defined_tests")
        for p in integrated["profiles"] if p["code"] != "3470"
    )
