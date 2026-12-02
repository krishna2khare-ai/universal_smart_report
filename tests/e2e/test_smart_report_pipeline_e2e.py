"""FR-QA-02 / FR-PDF-01 / FR-PDF-07: the shared pipeline end to end on a synthetic digital PDF.

Every stage is real except knowledge retrieval and the LLM (stub_knowledge).
"""
from __future__ import annotations

import json
import shutil
import uuid

import pytest
from e2e_helpers import TEST_PACK, contains_identifier, flat, pdf_links, pdf_metadata, pdf_pages

from app.services.report_generation.pdf_generator import GENERATED_REPORT_MARKER
from app.services.smart_report import pipeline

BANNER = "DRAFT \N{EM DASH} PENDING CLINICIAN REVIEW"
SOURCE = TEST_PACK / "training" / "TRN_001_digital_cbc.pdf"
GROUND_TRUTH = json.loads((TEST_PACK / "training" / "ground_truth.json").read_text(encoding="utf-8"))
EXPECTED_ROWS = [
    tuple(row)
    for page in GROUND_TRUTH["training/TRN_001_digital_cbc.pdf"]["pages"]
    for row in page["observations"]
]
UPLOAD_NAME = "SYNTHETIC PATIENT ZETA cbc.pdf"
# Printed in the synthetic source header, plus the name-like upload filename.
SOURCE_IDENTIFIERS = ("TEST PATIENT", "SYN-TRN-001", "SYNTHETIC PATIENT ZETA")


def report_rows(report: dict) -> list[dict]:
    return [row for panel in report["panels"] for row in panel["observations"]]


@pytest.fixture
def generated(lane_storage, stub_knowledge, tmp_path):
    upload = tmp_path / "upload.pdf"
    shutil.copy2(SOURCE, upload)
    result = pipeline.generate_smart_report(upload, original_filename=UPLOAD_NAME)
    report = json.loads(result.json_path.read_text(encoding="utf-8"))
    return result, report, lane_storage, stub_knowledge


def test_outputs_land_in_generated_reports_of_the_configured_storage(generated):
    result, report, storage, _ = generated
    reports = storage / "generated_reports"

    # FR-VIS-02 (amendment 2 replaces FR-PDF-07's name): <doc_id>_smart_report_<variant>_draft.pdf.
    assert result.pdf_path == reports / f"{result.document_id}_smart_report_classic_draft.pdf"
    assert result.json_path == reports / f"{result.document_id}_smart_report.json"
    assert sorted(path.name for path in reports.iterdir()) == sorted([result.pdf_path.name, result.json_path.name])
    assert (storage / "processed" / result.document_id / "structured_observations.json").is_file()
    assert report["outputs"] == {
        "pdf": str(result.pdf_path), "json": str(result.json_path), "variants": {"classic": str(result.pdf_path)},
    }
    assert report["source_document"]["original_filename"] == UPLOAD_NAME


def test_every_page_shows_the_draft_banner_and_the_pdf_is_marked(generated):
    result, report, _, _ = generated
    pages = pdf_pages(result.pdf_path)

    assert pages and all(BANNER in page for page in pages)
    assert GENERATED_REPORT_MARKER in pdf_metadata(result.pdf_path)["subject"]
    assert report["report_status"] == "DRAFT_PENDING_REVIEW"
    assert report["release_approved"] is False
    assert report["banner"] == BANNER


def test_every_source_observation_is_reproduced_verbatim(generated):
    """Count, names, values, units and ranges match the ground truth; none is dropped."""
    result, report, _, _ = generated
    rows = report_rows(report)
    text = flat(" ".join(pdf_pages(result.pdf_path)))

    assert report["overview"]["total_observations"] == len(EXPECTED_ROWS) == 5
    assert [(row["test_name"], row["value"], row["unit"], row["reference_range"]) for row in rows] == EXPECTED_ROWS
    for name, value, unit, reference_range in EXPECTED_ROWS:
        assert f"{name} {value} {unit} {reference_range}" in text


def test_explanations_are_cited_and_linked(generated):
    result, report, _, stub = generated
    explained = [row for row in report_rows(report) if row["explanation"]["state"] == "EXPLAINED"]
    links = pdf_links(result.pdf_path)

    assert stub.prompts, "the stubbed LLM was never called: the explanation seam moved"
    assert explained
    assert report["overview"]["explained"] == len(explained)
    for row in explained:
        assert row["explanation"]["sources"]
        assert all(source["url"] in links for source in row["explanation"]["sources"])


def test_no_patient_identifier_reaches_the_llm_or_retriever(generated):
    """BR-SR-08 on the real stages: header identifiers and the upload filename stay local."""
    _, _, _, stub = generated

    assert stub.prompts and stub.queries
    for sent in stub.prompts + stub.queries:
        for identifier in SOURCE_IDENTIFIERS:
            assert not contains_identifier(sent, identifier), identifier


# ---------------------------------------------------------------------------
# Pipeline behaviour with the extraction stages replaced by fixtures
# ---------------------------------------------------------------------------

PATIENT = {
    "patient": {
        "patient_name": "SYNTHETIC PATIENT OMEGA",
        "patient_id": "SYN-ID-4242",
        "age": "52",
        "age_unit": "Years",
        "sex": "Female",
        "referred_by": "SYNTHETIC REFERRER",
        "laboratory_name": "SYNTHETIC LABORATORY",
    }
}
OBSERVATIONS = [
    {
        "test_name": "Haemoglobin", "original_test_name": "Haemoglobin", "normalized_test_name": "Hemoglobin",
        "result": "10.1", "unit": "g/dL", "reference_range": "12.0 - 15.5", "source_page": 1,
        "value_type": "NUMERIC", "specimen": "BLOOD", "panel": "Complete Blood Count",
        "section_path": ["HEMATOLOGY", "Complete Blood Count"], "mapping_status": "MATCHED", "range_comparison": "LOW",
    },
    {
        "test_name": "Pus cells", "original_test_name": "Pus cells", "normalized_test_name": "Urine white blood cells",
        "result": "2-3", "unit": "/hpf", "reference_range": "0 - 5", "source_page": 2,
        "value_type": "RANGE", "specimen": "URINE", "panel": "Urinalysis",
        "section_path": ["CLINICAL PATHOLOGY", "Urine Microscopy"], "mapping_status": "MATCHED", "range_comparison": "UNCLASSIFIED",
    },
    {
        "test_name": "Mystery Marker X", "original_test_name": "Mystery Marker X", "normalized_test_name": None,
        "result": "4.2", "unit": "U/L", "reference_range": "1 - 5", "source_page": 2,
        "value_type": "NUMERIC", "specimen": None, "panel": "Biochemistry",
        "section_path": ["BIOCHEMISTRY"], "mapping_status": "UNMATCHED", "range_comparison": "NORMAL",
    },
]


PATIENT_IDENTIFIERS = ("SYNTHETIC PATIENT OMEGA", "SYN-ID-4242", "SYNTHETIC REFERRER", "SYNTHETIC LABORATORY")


@pytest.fixture
def fixture_stages(monkeypatch, lane_storage, tmp_path):
    """Replace ingest..extraction with fixtures; adapter, explanations and outputs stay real."""
    metadata_file = tmp_path / "document_metadata.json"
    metadata_file.write_text(json.dumps(PATIENT), encoding="utf-8")
    document_id = str(uuid.uuid4())
    extraction = {
        "document_id": document_id,
        "original_filename": "SYNTHETIC PATIENT OMEGA.pdf",
        "observations": OBSERVATIONS,
        "processing_warnings": [{"stage": "extraction", "message": "Synthetic dropped-row warning"}],
    }
    monkeypatch.setattr(pipeline, "_ingest", lambda path, name: {
        "document_id": document_id, "original_filename": name, "document_type": "DIGITAL_PDF",
        "inspection": {"page_count": 2},
    })
    monkeypatch.setattr(pipeline, "_process_pages", lambda doc: {"pages": [{}], "document_metadata_file": str(metadata_file)})
    monkeypatch.setattr(pipeline, "_run_ocr_if_needed", lambda doc, manifest: None)
    monkeypatch.setattr(pipeline, "_unified_extraction", lambda doc: None)
    monkeypatch.setattr(pipeline, "_extract_observations", lambda doc: extraction)

    def run(**kwargs):
        return pipeline.generate_smart_report(SOURCE, original_filename="SYNTHETIC PATIENT OMEGA.pdf", **kwargs)

    return run


def test_patient_details_are_shown_but_never_sent_to_the_llm(fixture_stages, stub_knowledge):
    result = fixture_stages()
    text = flat(" ".join(pdf_pages(result.pdf_path)))

    assert "Patient name SYNTHETIC PATIENT OMEGA" in text
    assert "Patient ID SYN-ID-4242" in text
    assert "Laboratory SYNTHETIC LABORATORY" in text
    assert stub_knowledge.prompts
    for sent in stub_knowledge.prompts + stub_knowledge.queries:
        for identifier in PATIENT_IDENTIFIERS:
            assert not contains_identifier(sent, identifier), identifier


def test_explanation_stage_receives_no_patient_identifiers(fixture_stages, monkeypatch):
    """BR-SR-08 at the seam: whatever the explanation stage does, it never holds identifiers."""
    import app.services.smart_report.generation.rag_report_integration as integration

    seen = []

    def spy(payload, *args, **kwargs):
        seen.append(json.dumps(payload, default=str))
        return {**payload, "test_explanations": []}

    monkeypatch.setattr(integration, "attach_rag_explanations", spy)
    fixture_stages()

    assert len(seen) == 1
    for identifier in PATIENT_IDENTIFIERS:
        assert identifier not in seen[0]


def test_panels_statuses_and_unmatched_rows_reach_the_report(fixture_stages, stub_knowledge):
    result = fixture_stages()
    overview = result.report["overview"]
    rows = report_rows(result.report)

    assert [panel["name"] for panel in overview["panels"]] == ["Complete Blood Count", "Urinalysis", "Biochemistry"]
    assert [row["status"] for row in rows] == ["LOW", "UNCLASSIFIED", "NORMAL"]
    assert (overview["normal"], overview["abnormal"], overview["unclassified"]) == (1, 1, 1)
    assert rows[2]["test_name"] == "Mystery Marker X" and rows[2]["mapping_status"] == "UNMATCHED"
    assert {"stage": "extraction", "message": "Synthetic dropped-row warning"} in result.report["processing_warnings"]


def test_explanations_switched_off_make_no_llm_call(fixture_stages, stub_knowledge):
    result = fixture_stages(include_explanations=False)

    assert stub_knowledge.prompts == [] and stub_knowledge.queries == []
    assert {row["explanation"]["state"] for row in report_rows(result.report)} == {"NOT_REQUESTED"}
    text = flat(" ".join(pdf_pages(result.pdf_path)))
    assert text.count("Explanations were switched off for this run") == 1
    assert "Not requested" not in text and "were not requested" not in text


def test_unavailable_explanation_service_still_produces_the_report(fixture_stages, stub_knowledge, monkeypatch):
    """OQ-SR-06: the report is generated, every row says unavailable, and a warning says why."""
    import app.services.smart_report.generation.rag_report_integration as integration

    def unavailable(payload, *args, **kwargs):
        raise RuntimeError("knowledge service offline")

    monkeypatch.setattr(integration, "attach_rag_explanations", unavailable)
    result = fixture_stages()

    assert result.pdf_path.is_file()
    assert {row["explanation"]["state"] for row in report_rows(result.report)} == {"EXPLANATION_UNAVAILABLE"}
    stages = [warning["stage"] for warning in result.report["processing_warnings"]]
    assert "explanations" in stages and "knowledge coverage" in stages


@pytest.mark.parametrize(
    ("error", "client_error"),
    [(ValueError("extraction incomplete"), True), (RuntimeError("parser crashed"), False)],
)
def test_stage_failure_is_reported_and_writes_no_report(fixture_stages, lane_storage, monkeypatch, error, client_error):
    def fail(document_id):
        raise error

    monkeypatch.setattr(pipeline, "_unified_extraction", fail)
    with pytest.raises(pipeline.PipelineStageError) as caught:
        fixture_stages(include_explanations=False)

    assert caught.value.stage == "unified extraction"
    assert caught.value.client_error is client_error
    assert not (lane_storage / "generated_reports").exists()


# ---------------------------------------------------------------------------
# Payload helpers
# ---------------------------------------------------------------------------

def adapter_payload(observations):
    return {"hierarchy": {"standalone_tests": [{"results": [
        {
            "integration_identity": f"id{index}",
            "semantic_values": {"test_name": item["original_test_name"], "result_value": item["result"]},
            "source_values": {"source_page": item["source_page"]},
        }
        for index, item in enumerate(observations)
    ]}]}}


def test_observation_records_follow_adapter_order():
    payload = adapter_payload(OBSERVATIONS)
    assert pipeline.attach_observation_records(payload, OBSERVATIONS) == []
    results = payload["hierarchy"]["standalone_tests"][0]["results"]
    assert [result["observation"]["panel"] for result in results] == ["Complete Blood Count", "Urinalysis", "Biochemistry"]


def test_observation_records_fall_back_to_page_name_value_matching():
    """If the adapter reorders or drops results, records still land on the right result."""
    payload = adapter_payload(list(reversed(OBSERVATIONS[:2])))
    warnings = pipeline.attach_observation_records(payload, OBSERVATIONS)
    results = payload["hierarchy"]["standalone_tests"][0]["results"]

    assert [result["observation"]["original_test_name"] for result in results] == ["Pus cells", "Haemoglobin"]
    assert warnings == []


def test_unlinked_results_are_reported():
    payload = adapter_payload(OBSERVATIONS)
    payload["hierarchy"]["standalone_tests"][0]["results"][0]["semantic_values"]["result_value"] = "99.9"

    warnings = pipeline.attach_observation_records(payload, OBSERVATIONS)

    assert len(warnings) == 1 and "1 result(s)" in warnings[0]["message"]


def test_patient_metadata_prefers_amendment_c_keys_and_falls_back_to_legacy_fields():
    legacy = {
        "patient": {
            "name": {"value": "LEGACY NAME", "status": "EXTRACTED"},
            "gender": {"value": "Male"},
            "pid_no": {"value": "PID-1"},
            "patient_name": {"value": "AMENDMENT C NAME"},
        },
        "report": {"referring_provider": {"value": "SYNTHETIC DOCTOR"}},
    }
    metadata = pipeline.patient_metadata_from_document(legacy)

    assert metadata["patient_name"] == "AMENDMENT C NAME"
    assert metadata["sex"] == "Male"
    assert metadata["referred_by"] == "SYNTHETIC DOCTOR"
    assert metadata["patient_id"] is None and metadata["pid_no"] == "PID-1"
    assert metadata["report_date"] is None
