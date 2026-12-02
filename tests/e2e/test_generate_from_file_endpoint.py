"""POST /api/v1/reports/generate-from-file is a thin wrapper over the shared pipeline (FR-PDF-01, FR-EXT-07)."""
from __future__ import annotations

import io

import pytest
from e2e_helpers import payload, result
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from app.api import reports
from app.services.report_generation.pdf_generator import generate_report_pdf
from app.services.smart_report import pipeline
from app.services.smart_report.pipeline import InputRejected, PipelineStageError, RejectionReason


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(reports.router)
    return TestClient(app)


def post(client, content: bytes, filename: str = "SYNTHETIC REPORT.pdf", **form):
    return client.post(
        "/api/v1/reports/generate-from-file",
        files={"file": (filename, io.BytesIO(content), "application/pdf")},
        data=form,
    )


def test_success_returns_the_stored_pdf_and_passes_upload_details(client, monkeypatch, tmp_path):
    pdf = generate_report_pdf(payload([result("r1", "Haemoglobin", "13.4", "g/dL", "12.0 - 15.5")]), tmp_path / "out.pdf")
    calls = []

    def fake_pipeline(path, *, original_filename, include_explanations, variants):
        calls.append((path.read_bytes(), original_filename, include_explanations))
        assert variants == "classic", "the default variant is classic (FR-VIS-02)"
        return pipeline.SmartReportResult("doc-123", pdf, tmp_path / "out.json", {})

    monkeypatch.setattr(pipeline, "generate_smart_report", fake_pipeline)
    response = post(client, b"%PDF-1.4 synthetic", include_test_explanations="false")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["x-smart-report-document-id"] == "doc-123"
    assert response.headers["content-disposition"].endswith("SYNTHETIC%20REPORT_smart_report_draft.pdf")
    assert response.content == pdf.read_bytes()
    assert calls == [(b"%PDF-1.4 synthetic", "SYNTHETIC REPORT.pdf", False)]
    assert pdf.is_file(), "the stored report must not be deleted after the response"


@pytest.mark.parametrize(
    ("reason", "status"),
    [
        (RejectionReason.NOT_A_PDF, 415),
        (RejectionReason.UNREADABLE_PDF, 422),
        (RejectionReason.GENERATED_SMART_REPORT, 422),
        (RejectionReason.NO_OBSERVATIONS, 422),
    ],
)
def test_rejections_map_to_4xx_with_a_reason(client, monkeypatch, reason, status):
    def reject(*args, **kwargs):
        raise InputRejected(reason, f"synthetic {reason.value} message")

    monkeypatch.setattr(pipeline, "generate_smart_report", reject)
    response = post(client, b"%PDF-1.4 synthetic")

    assert response.status_code == status
    assert response.json()["detail"]["reason"] == reason.value
    assert response.json()["detail"]["message"] == f"synthetic {reason.value} message"


def test_real_image_upload_is_rejected_before_anything_is_stored(client, lane_storage):
    buffer = io.BytesIO()
    Image.new("RGB", (20, 20), "white").save(buffer, format="PNG")

    response = post(client, buffer.getvalue(), filename="photo.png")

    assert response.status_code == 415
    assert response.json()["detail"]["reason"] == "NOT_A_PDF"
    assert not any(path.is_file() for path in lane_storage.rglob("*") if "loinc" not in path.name)


def test_stage_errors_are_422_for_input_faults_and_500_otherwise(client, monkeypatch):
    errors = iter([
        PipelineStageError("unified extraction", "Document extraction is incomplete", client_error=True),
        PipelineStageError("page processing", "RuntimeError: secret internal detail", client_error=False),
    ])

    def fail(*args, **kwargs):
        raise next(errors)

    monkeypatch.setattr(pipeline, "generate_smart_report", fail)
    client_fault = post(client, b"%PDF-1.4 synthetic")
    internal = post(client, b"%PDF-1.4 synthetic")

    assert client_fault.status_code == 422
    assert client_fault.json()["detail"] == {"stage": "unified extraction", "message": "Document extraction is incomplete"}
    assert internal.status_code == 500
    assert internal.json()["detail"]["stage"] == "page processing"
    assert "secret internal detail" not in internal.text


def test_empty_upload_is_rejected_without_calling_the_pipeline(client, monkeypatch):
    monkeypatch.setattr(pipeline, "generate_smart_report", lambda *a, **k: pytest.fail("pipeline must not run"))

    response = post(client, b"")

    assert response.status_code == 422
    assert response.json()["detail"]["stage"] == "upload"


def test_temporary_upload_is_removed(client, monkeypatch, tmp_path):
    seen = []

    def reject(path, **kwargs):
        seen.append(path)
        raise InputRejected(RejectionReason.UNREADABLE_PDF, "synthetic")

    monkeypatch.setattr(pipeline, "generate_smart_report", reject)
    post(client, b"%PDF-1.4 synthetic")

    assert seen and not seen[0].exists() and not seen[0].parent.exists()
