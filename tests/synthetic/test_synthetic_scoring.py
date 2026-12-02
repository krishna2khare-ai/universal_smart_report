"""FR-SYN-04: the scorer, and the oracle rules it shares with the answer keys.

A perfect output is built from a key; each test then breaks one thing and
asserts the score moves by exactly that thing.
"""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path

import pytest

from scripts.synthetic import score_extraction as scorer
from scripts.synthetic.oracle import EN_DASH, fold, parse_number, range_comparison

PROJECT_ROOT = Path(__file__).resolve().parents[2]
FIXTURES = PROJECT_ROOT / "tests" / "fixtures" / "synthetic_lab_reports"
MANIFEST = json.loads((FIXTURES / "manifest.json").read_text(encoding="utf-8"))
MEASUREMENT = {"percent": "PERCENT", "absolute": "ABSOLUTE_COUNT"}


def _key(stem_prefix: str) -> dict:
    entry = next(entry for entry in MANIFEST["documents"] if entry["stem"].startswith(stem_prefix))
    return json.loads((FIXTURES / entry["answer_key"]).read_text(encoding="utf-8"))


def perfect_observations(key: dict) -> dict:
    observations = []
    for row in key["observations"]:
        observations.append({
            "test_name": row["test_name"], "original_test_name": row["test_name"], "result": row["value"],
            "unit": row["unit"], "reference_range": row["reference_range"], "source_page": row["page"],
            "normalized_test_name": row["normalized_name_any_of"][0], "specimen": row["specimen"].upper(),
            "panel": row["panel_any_of"][0], "measurement_type": MEASUREMENT.get(row.get("kind")),
            "range_comparison": row.get("range_comparison"), "loinc_code": None,
        })
    return {"observations": observations, "processing_warnings": []}


def perfect_metadata(key: dict) -> dict:
    meta = key["patient_metadata"]
    reported = meta["certified_datetime_any_of"]
    return {"patient": {
        "patient_name": meta["patient_name"], "patient_id": meta["patient_id"], "age": meta["age"],
        "age_unit": meta["age_unit"], "sex": meta["sex"], "report_date": meta["report_date"],
        "registered_datetime": meta["registered_datetime"], "collected_datetime": meta["sample_collected_datetime"],
        "reported_datetime": reported[-1] if reported else None, "referred_by": meta["referred_by"],
        "laboratory_name": meta["laboratory_name"],
    }}


def _full_marks(result: dict) -> bool:
    return (result["count_exact"] and not result["missing"] and not result["extra"]
            and result["all_four_exact"] == result["expected_count"]
            and all(result["field_matches"][f] == result["field_applicable"][f] for f in result["field_matches"])
            and result["metadata_matches"] == len(scorer.METADATA_FIELDS)
            and not result["forbidden_loinc_violations"] and not result["admin_text_as_observation"])


# ---- oracle rules (BR-SR-04, COMPARISON RULE) ----

@pytest.mark.parametrize("value, reference, value_type, expected", [
    ("13.5", "7.4-11.0", "numeric", "HIGH"),
    ("28.6", "30-35", "numeric", "LOW"),
    ("03", "3-8", "numeric", "NORMAL"),          # inclusive lower bound, zero-padded value
    ("50.0", "18.0-50.0", "numeric", "NORMAL"),  # inclusive upper bound
    ("7,400", "4,000 - 11,000", "numeric", "NORMAL"),
    ("2,45,000", "1,50,000 - 4,10,000", "numeric", "NORMAL"),
    ("200", "< 200", "numeric", "HIGH"),
    ("199", "<200", "numeric", "NORMAL"),
    ("40", "> 40", "numeric", "LOW"),
    ("6.5", "ACIDIC", "numeric", "UNCLASSIFIED"),
    ("2-4", "1-3/hpf", "range", "UNCLASSIFIED"),
    ("ABSENT", "Absent", "qualitative", "UNCLASSIFIED"),
    ("1:160", "<1:160", "text", "UNCLASSIFIED"),
])
def test_range_comparison_follows_br_sr_04(value, reference, value_type, expected):
    assert range_comparison(value, reference, value_type) == expected


def test_comparison_rule_folds_dashes_and_whitespace_only():
    assert fold(f"RDW {EN_DASH}CV  (Red Cell\nDistribution Width)") == "RDW -CV (Red Cell Distribution Width)"
    assert fold("Gm%") != fold("gm%")
    assert fold(None) is None


def test_parse_number_rejects_qualitative_and_range_values():
    assert parse_number("2,45,000") == 245000
    assert parse_number("06") == 6
    for text in ("2-3", "ABSENT", "1+", "1:80", "30ML", "<5"):
        assert parse_number(text) is None


# ---- scorer ----

@pytest.mark.parametrize("entry", MANIFEST["documents"], ids=[e["stem"] for e in MANIFEST["documents"]])
def test_perfect_output_scores_full_marks_on_every_synthetic_key(entry):
    key = json.loads((FIXTURES / entry["answer_key"]).read_text(encoding="utf-8"))
    result = scorer.score_document(key, perfect_observations(key), perfect_metadata(key))
    assert _full_marks(result), result["rows"]


def test_one_wrong_value_costs_exactly_one_value_match():
    key = _key("SYN_01_")
    output = perfect_observations(key)
    output["observations"][3]["result"] = "999"
    result = scorer.score_document(key, output, perfect_metadata(key))
    n = key["observation_count"]
    assert result["field_matches"]["value"] == n - 1
    assert result["field_matches"]["name"] == result["field_matches"]["unit"] == result["field_matches"]["range"] == n
    assert result["all_four_exact"] == n - 1


def test_dropped_observation_is_reported_missing_and_counts_as_a_miss():
    key = _key("SYN_04_")
    output = perfect_observations(key)
    dropped = output["observations"].pop(2)
    result = scorer.score_document(key, output)
    assert not result["count_exact"]
    assert result["missing"] == [dropped["test_name"]]
    assert result["field_matches"]["name"] == key["observation_count"] - 1
    assert result["field_applicable"]["name"] == key["observation_count"]


def test_forbidden_loinc_assignment_is_counted_as_a_violation():
    key = _key("SYN_01_")
    output = perfect_observations(key)
    index = next(i for i, row in enumerate(key["observations"]) if row["forbidden_loinc"])
    output["observations"][index]["loinc_code"] = key["observations"][index]["forbidden_loinc"][0]
    result = scorer.score_document(key, output)
    assert len(result["forbidden_loinc_violations"]) == 1


def test_administrative_text_extracted_as_an_observation_is_flagged():
    key = _key("SYN_01_")
    output = perfect_observations(key)
    for name in ("--End of Report --", "Page 2 of 4", "Verified & Certified By"):
        output["observations"].append({"test_name": name, "result": "", "source_page": 2})
    result = scorer.score_document(key, output)
    assert len(result["admin_text_as_observation"]) == 3
    assert not result["count_exact"]


def test_en_dash_in_extracted_name_matches_the_folded_key_name():
    key = _key("SYN_01_")
    index = next(i for i, row in enumerate(key["observations"]) if row.get("$note"))
    output = perfect_observations(key)
    output["observations"][index]["original_test_name"] = key["observations"][index]["test_name"].replace(
        "RDW -CV", f"RDW {EN_DASH}CV")
    result = scorer.score_document(key, output)
    assert result["field_matches"]["name"] == key["observation_count"]


def test_blank_unit_string_matches_a_null_unit_and_a_wrong_unit_does_not():
    key = _key("SYN_03_")
    output = perfect_observations(key)
    unitless = [i for i, row in enumerate(key["observations"]) if row["unit"] is None]
    output["observations"][unitless[0]]["unit"] = ""
    output["observations"][unitless[1]]["unit"] = "/hpf"
    result = scorer.score_document(key, output)
    assert result["field_matches"]["unit"] == key["observation_count"] - 1


def test_row_on_the_wrong_page_is_still_matched_but_counted():
    key = _key("SYN_01_")
    output = perfect_observations(key)
    output["observations"][0]["source_page"] = 2
    result = scorer.score_document(key, output)
    assert result["matched"] == key["observation_count"]
    assert result["page_mismatches"] == 1


def test_percent_and_absolute_kinds_are_scored_from_measurement_type():
    key = _key("SYN_01_")
    output = perfect_observations(key)
    index = next(i for i, row in enumerate(key["observations"]) if row.get("kind") == "absolute")
    output["observations"][index]["measurement_type"] = "PERCENT"
    result = scorer.score_document(key, output)
    assert result["field_matches"]["kind"] == result["field_applicable"]["kind"] - 1


def test_metadata_reads_contract_fields_and_legacy_value_dicts():
    key = _key("SYN_02_")
    meta = key["patient_metadata"]
    legacy = {"patient": {"name": {"value": meta["patient_name"], "status": "FOUND"},
                          "gender": {"value": meta["sex"], "status": "FOUND"}}}
    results = scorer.score_metadata(meta, legacy)
    assert results["patient_name"]["match"] and results["sex"]["match"]
    assert not results["patient_id"]["match"]
    wrong = perfect_metadata(key)
    wrong["patient"]["reported_datetime"] = "01/01/1999 1:00 am"
    assert not scorer.score_metadata(meta, wrong)["reported_datetime"]["match"]
    # laboratory_name is null in the S1 layout: an inferred name is a miss.
    inferred = perfect_metadata(key)
    inferred["patient"]["laboratory_name"] = "SOME LAB"
    assert not scorer.score_metadata(meta, inferred)["laboratory_name"]["match"]


def test_scores_the_real_s1_oracle_format():
    """The scorer must work on the S1 key itself; fails (not skips) when the real key is absent (FR-QA-05)."""
    storage = Path(os.environ.get("SMART_REPORT_STORAGE_DIR") or PROJECT_ROOT / "storage")
    path = storage / "validation" / "expected" / "S1_58c919b7.expected.json"
    assert path.is_file(), f"real S1 key not found at {path}; set SMART_REPORT_STORAGE_DIR"
    key = json.loads(path.read_text(encoding="utf-8"))
    result = scorer.score_document(key, perfect_observations(key), perfect_metadata(key))
    assert result["expected_count"] == 40
    assert _full_marks(result)
    broken = perfect_observations(key)
    broken["observations"] = broken["observations"][:39]
    assert scorer.score_document(key, broken)["missing"]


def test_cli_scores_a_manifest_and_reports_missing_outputs(tmp_path, capsys):
    outputs = tmp_path / "outputs"
    first = MANIFEST["documents"][0]
    key = json.loads((FIXTURES / first["answer_key"]).read_text(encoding="utf-8"))
    (outputs / first["stem"]).mkdir(parents=True)
    (outputs / first["stem"] / "structured_observations.json").write_text(json.dumps(perfect_observations(key)))
    (outputs / first["stem"] / "document_metadata.json").write_text(json.dumps(perfect_metadata(key)))
    json_out = tmp_path / "scores.json"
    code = scorer.main(["--manifest", str(FIXTURES / "manifest.json"), "--outputs-root", str(outputs),
                        "--json-out", str(json_out)])
    assert code == 0
    printed = capsys.readouterr().out
    assert first["stem"] in printed and "missing structured_observations.json" in printed
    scores = json.loads(json_out.read_text())
    assert scores["summary"]["documents"] == 20
    assert scores["summary"]["matched_observations"] == key["observation_count"]
    assert scores["summary"]["expected_observations"] == sum(e["observation_count"] for e in MANIFEST["documents"])


def test_cli_rejects_unpaired_key_and_output():
    with pytest.raises(SystemExit):
        scorer.main(["--key", "a.json"])


def test_scoring_does_not_mutate_the_key():
    key = _key("SYN_05_")
    before = copy.deepcopy(key)
    scorer.score_document(key, perfect_observations(key), perfect_metadata(key))
    assert key == before
