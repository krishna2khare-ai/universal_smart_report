import json
from collections import Counter

from app.core.paths import ingested_dir, validation_expected_dir
from app.services.observation_extraction.parser import extract_document

DOC_ID = "58c919b7-08be-4d44-a1f3-89916ea1107c"
DASHES = "".join(chr(c) for c in (0x2013, 0x2014))


def _fold(text):
    if text is None:
        return None
    for dash in DASHES:
        text = text.replace(dash, "-")
    return " ".join(text.split())


def test_biswanath_report_has_all_source_rows():
    """FR-EXT-08 / FR-QA-05: real-data acceptance; fails (never skips) when the data is absent."""
    pdf = ingested_dir() / f"{DOC_ID}.pdf"
    key = json.loads((validation_expected_dir() / "S1_58c919b7.expected.json").read_text(encoding="utf-8"))
    data = extract_document(pdf, DOC_ID)
    observations = data["observations"]
    assert data["total_pages"] == 4
    assert len(observations) == 40
    assert Counter(o["source_page"] for o in observations) == {1: 19, 2: 5, 3: 16}
    assert all(o["review_status"] == "PENDING_REVIEW" for o in observations)
    for expected, actual in zip(key["observations"], observations):
        assert _fold(actual["original_test_name"]) == _fold(expected["test_name"])
        assert actual["result"] == expected["value"]
        assert actual["unit"] == expected["unit"]
        assert _fold(actual["reference_range"]) == _fold(expected["reference_range"])
        assert actual["source_page"] == expected["page"]
        assert (actual["normalized_test_name"] or "").casefold() in expected["normalized_name_any_of"]
        assert (actual["specimen"] or "").casefold() == expected["specimen"]
        assert actual["panel"] in expected["panel_any_of"]
        assert not ({actual["loinc_code"], *actual["candidate_loinc_codes"]} & set(expected["forbidden_loinc"]))
    meta = data["patient_metadata"]
    for field in ("patient_name", "patient_id", "age", "age_unit", "sex", "report_date", "referred_by", "laboratory_name"):
        assert meta[field] == key["patient_metadata"][field], field
