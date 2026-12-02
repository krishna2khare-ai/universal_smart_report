"""FR-EXT-07 / FR-QA-03 / BR-SR-13: invalid inputs are rejected and produce no report."""
from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest
from PIL import Image
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from e2e_helpers import TEST_PACK, payload, result

from app.services.report_generation.pdf_generator import generate_report_pdf
from app.services.smart_report import pipeline
from app.services.smart_report.pipeline import InputRejected, RejectionReason


def text_pdf(path: Path, lines: list[str], **metadata: str) -> Path:
    document = canvas.Canvas(str(path), pagesize=A4)
    for key, value in metadata.items():
        getattr(document, f"set{key.title()}")(value)
    y = 800
    for line in lines:
        document.drawString(50, y, line)
        y -= 16
    document.save()
    return path


def assert_nothing_written(storage: Path, *, ingested: bool = False) -> None:
    reports = storage / "generated_reports"
    assert not reports.exists() or not any(reports.iterdir())
    if not ingested:
        stored = storage / "ingested"
        assert not stored.exists() or not any(p for p in stored.rglob("*") if p.is_file())


def reject(path: Path, **kwargs) -> InputRejected:
    with pytest.raises(InputRejected) as caught:
        pipeline.generate_smart_report(path, **kwargs)
    return caught.value


def test_image_upload_is_rejected_with_415(lane_storage, tmp_path):
    image = tmp_path / "scan.png"
    Image.new("RGB", (40, 40), "white").save(image)

    rejection = reject(image)

    assert rejection.reason is RejectionReason.NOT_A_PDF
    assert rejection.http_status == 415
    assert "Images are not accepted" in rejection.message
    assert_nothing_written(lane_storage)


def test_image_bytes_named_pdf_are_rejected(lane_storage, tmp_path):
    disguised = tmp_path / "report.pdf"
    Image.new("RGB", (40, 40), "white").save(disguised, format="PNG")

    assert reject(disguised).reason is RejectionReason.NOT_A_PDF
    assert_nothing_written(lane_storage)


def test_corrupt_pdf_is_rejected(lane_storage, tmp_path):
    corrupt = tmp_path / "corrupt.pdf"
    corrupt.write_bytes(b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog")

    rejection = reject(corrupt)

    assert rejection.reason is RejectionReason.UNREADABLE_PDF
    assert rejection.http_status == 422
    assert_nothing_written(lane_storage)


def test_password_protected_pdf_is_rejected(lane_storage, tmp_path):
    source = text_pdf(tmp_path / "plain.pdf", ["Haemoglobin 13.4 g/dL 12.0 - 15.5"])
    locked = tmp_path / "locked.pdf"
    with pymupdf.open(source) as document:
        document.save(locked, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="synthetic", owner_pw="synthetic-owner")

    assert reject(locked).reason is RejectionReason.UNREADABLE_PDF
    assert_nothing_written(lane_storage)


def test_generated_smart_report_is_rejected(lane_storage, tmp_path):
    """OQ-SR-07: our own output offered back as input is refused."""
    generated = generate_report_pdf(
        payload([result("r1", "Haemoglobin", "13.4", "g/dL", "12.0 - 15.5")]), tmp_path / "generated.pdf"
    )

    rejection = reject(generated)

    assert rejection.reason is RejectionReason.GENERATED_SMART_REPORT
    assert_nothing_written(lane_storage)


def test_generated_report_without_marker_is_detected_by_banner(tmp_path):
    """A generated report whose metadata was stripped is still caught by its page-1 banner."""
    generated = generate_report_pdf(
        payload([result("r1", "Haemoglobin", "13.4", "g/dL", "12.0 - 15.5")]), tmp_path / "generated.pdf"
    )
    stripped = tmp_path / "stripped.pdf"
    with pymupdf.open(generated) as document:
        document.set_metadata({})
        document.save(stripped)

    with pymupdf.open(stripped) as document:
        assert "universal-smart-report" not in str(document.metadata).lower()
        assert pipeline.is_generated_smart_report(document)


def test_earlier_generator_output_is_rejected(lane_storage, tmp_path):
    """Reports made by the previous generator (title 'Smart Health Report ... Draft') are refused too."""
    earlier = text_pdf(
        tmp_path / "earlier.pdf",
        ["Laboratory Report", "OurLabz Smart Health Report - Educational explanations - Draft for review"],
        title="ourlabz Smart Health Report - Draft",
    )

    assert reject(earlier).reason is RejectionReason.GENERATED_SMART_REPORT
    assert_nothing_written(lane_storage)


@pytest.mark.parametrize("pdf", sorted(TEST_PACK.glob("*/*.pdf")), ids=lambda path: path.name)
def test_original_synthetic_reports_are_not_mistaken_for_generated_ones(pdf):
    """Their title is 'Synthetic Smart Report Test Document'; that must not trip the detector."""
    with pymupdf.open(pdf) as document:
        assert not pipeline.is_generated_smart_report(document)


def test_pdf_without_observations_is_rejected_after_extraction(lane_storage, tmp_path):
    """Zero observations: rejected by the real extraction stages, still no report written."""
    letter = text_pdf(
        tmp_path / "letter.pdf",
        [
            "SYNTHETIC CLINIC - TEST DATA ONLY",
            "Dear colleague,",
            "Thank you for seeing this synthetic person at the outpatient clinic today.",
            "Please arrange a routine follow-up appointment in three months.",
            "This letter contains no laboratory results.",
        ],
    )

    rejection = reject(letter, include_explanations=False)

    assert rejection.reason is RejectionReason.NO_OBSERVATIONS
    assert rejection.stage == "observation extraction"
    assert_nothing_written(lane_storage, ingested=True)
    assert (lane_storage / "ingested").exists(), "the stages must have run inside the lane storage"


def test_missing_input_file_raises_file_not_found(tmp_path):
    with pytest.raises(FileNotFoundError):
        pipeline.generate_smart_report(tmp_path / "absent.pdf")
