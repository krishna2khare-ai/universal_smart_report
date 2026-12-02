"""Combine existing PyMuPDF and RapidOCR artefacts into one page-wise schema.

This module is deliberately read-only with respect to the existing ingestion and
OCR artefacts. It does not run OCR, modify manifests, or delete/reprocess files.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


from app.core.paths import processed_dir
SCHEMA_VERSION = "1.1"


def _load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8-sig") as handle:
        value = json.load(handle)
    if not isinstance(value, dict):
        raise ValueError(f"Expected a JSON object in {path.name}")
    return value


def _safe_document_dir(document_id: str, processed_root: Path) -> Path:
    try:
        parsed = uuid.UUID(str(document_id))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("Invalid document ID; expected a UUID.") from exc

    root = processed_root.resolve()
    document_dir = (root / str(parsed)).resolve()
    try:
        document_dir.relative_to(root)
    except ValueError as exc:  # defensive path traversal guard
        raise ValueError("Invalid document storage path.") from exc
    return document_dir


def _read_text(path: Path) -> str:
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8-sig", errors="replace")


def _normalise_ocr_lines(ocr_data: dict[str, Any]) -> list[dict[str, Any]]:
    normalised: list[dict[str, Any]] = []
    for index, item in enumerate(ocr_data.get("lines", []), start=1):
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        confidence = item.get("confidence")
        try:
            confidence = float(confidence) if confidence is not None else None
        except (TypeError, ValueError):
            confidence = None
        if confidence is not None:
            confidence = max(0.0, min(1.0, confidence))
        status = item.get("confidence_status")
        if status not in {"ACCEPTED", "LOW_CONFIDENCE"}:
            status = "REVIEW_REQUIRED" if confidence is None else (
                "ACCEPTED" if confidence >= 0.50 else "LOW_CONFIDENCE"
            )
        normalised.append({
            "line_number": index,
            "text": text,
            "confidence": confidence,
            "confidence_status": status,
            "bounding_box": item.get("bounding_box"),
        })
    return normalised



def _classify_page_content(text: str) -> str:
    compact = " ".join((text or "").lower().split())

    if not compact:
        return "EMPTY"

    analyte_markers = (
        # CBC
        "haemoglobin", "hemoglobin", "rbc count", "pcv", "haematocrit",
        "mcv", "mch", "mchc", "rdw", "total wbc", "wbc count",
        "neutrophils", "lymphocytes", "monocytes", "eosinophils",
        "basophils", "platelet count", "mean platelet volume",
        "mpv", "pdw", "plcr",

        # Urine
        "urine routine analysis", "specific gravity", "reaction, ph",
        "pus cells", "epithelial cell", "ketone bodies",
        "bile pigments", "bile salts",

        # Biochemistry
        "biochemistry", "fasting blood glucose", "blood glucose",
        "glucose", "urea", "creatinine", "total cholesterol",
        "triglycerides", "hdl cholesterol", "ldl cholesterol",
        "bilirubin", "sgot", "sgpt", "alt", "ast", "uric acid",
        "calcium", "sodium", "potassium", "chloride",
        "alkaline phosphatase", "total protein", "albumin",
    )

    if any(marker in compact for marker in analyte_markers):
        return "CLINICAL_RESULTS"

    if any(marker in compact for marker in (
        "verified & certified",
        "consultant pathologist",
        "end of report",
    )):
        return "ADMINISTRATIVE"

    if any(marker in compact for marker in (
        "name", "registered date", "pid no", "age / gender",
    )):
        return "HEADER_ONLY"

    return "TEXT_ONLY"



def _load_digital_layout(document_dir: Path, page_number: int) -> dict[str, Any]:
    """Load coordinate data written by the ingestion page processor, if present."""
    layout_path = document_dir / "layout" / f"page_{page_number:03d}.json"
    if not layout_path.is_file():
        return {}
    try:
        return _load_json(layout_path)
    except (OSError, ValueError, json.JSONDecodeError):
        return {}


def build_unified_extraction(
    document_id: str,
    processed_root: Path | str | None = None,
) -> dict[str, Any]:
    """Build a normalised extraction payload from an existing page manifest.

    Digital pages are read from ``extracted_text/page_NNN.txt``. OCR pages are
    read from ``ocr/json/page_NNN.json`` (preferred), with ``ocr/text`` as a
    text-only fallback. Missing outputs are reported, never silently accepted.
    """
    root = Path(processed_root) if processed_root is not None else processed_dir()
    document_dir = _safe_document_dir(document_id, root)
    manifest_path = document_dir / "page_manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError("Page manifest not found. Process the document first.")

    manifest = _load_json(manifest_path)
    pages_out: list[dict[str, Any]] = []
    document_warnings: list[str] = []

    for page in sorted(manifest.get("pages", []), key=lambda page: int(page.get("page_number", 0))):
        page_number = int(page.get("page_number", 0))
        if page_number < 1:
            document_warnings.append("A manifest page had an invalid page number and was skipped.")
            continue

        page_type = str(page.get("page_type", "UNKNOWN")).upper()
        page_base: dict[str, Any] = {
            "page_number": page_number,
            "page_type": page_type,
            "extraction_method": None,
            "text": "",
            "lines": [],
            "layout": {},
            "content_type": "UNKNOWN",
            "confidence": None,
            "confidence_status": "NOT_APPLICABLE",
            "status": "PENDING",
            # Page-processing notes (e.g. FR-EXT-11 text-layer decode or OCR fallback).
            "warnings": [str(message) for message in page.get("warnings") or [] if message],
        }

        if page_type == "DIGITAL_TEXT":
            text_path = document_dir / "extracted_text" / f"page_{page_number:03d}.txt"
            text = _read_text(text_path)
            layout = _load_digital_layout(document_dir, page_number)
            page_base.update({
                "extraction_method": "PYMUPDF",
                "text": text,
                "lines": [
                    {"line_number": i, "text": line, "confidence": None,
                     "confidence_status": "NOT_APPLICABLE", "bounding_box": None}
                    for i, line in enumerate(text.splitlines(), start=1) if line.strip()
                ],
                "layout": layout,
                "content_type": _classify_page_content(text),
                "status": "EXTRACTED" if text.strip() else "MISSING_OUTPUT",
            })
            if text.strip() and not layout:
                page_base["warnings"].append(
                    "Coordinate layout is unavailable for this previously processed page. "
                    "Reprocess the source document with the updated page processor to generate it."
                )
            if not text.strip():
                page_base["content_type"] = "EMPTY"
                page_base["warnings"].append("Digital page text file is missing or empty.")

        elif page.get("ocr_required") or page_type in {"POTENTIALLY_SCANNED", "IMAGE"}:
            json_path = document_dir / "ocr" / "json" / f"page_{page_number:03d}.json"
            text_path = document_dir / "ocr" / "text" / f"page_{page_number:03d}.txt"
            if json_path.is_file():
                ocr_data = _load_json(json_path)
                lines = _normalise_ocr_lines(ocr_data)
                text = "\n".join(line["text"] for line in lines)
                confidences = [line["confidence"] for line in lines if line["confidence"] is not None]
                low_count = sum(line["confidence_status"] != "ACCEPTED" for line in lines)
                page_base.update({
                    "extraction_method": "RAPIDOCR",
                    "text": text,
                    "lines": lines,
                    "content_type": _classify_page_content(text),
                    "confidence": round(sum(confidences) / len(confidences), 4) if confidences else None,
                    "confidence_status": "REVIEW_REQUIRED" if low_count or not confidences else "ACCEPTED",
                    "status": "EXTRACTED" if text.strip() else "EMPTY_OCR_RESULT",
                })
                if low_count:
                    page_base["warnings"].append(f"{low_count} OCR line(s) require confidence review.")
                if not confidences and lines:
                    page_base["warnings"].append("OCR lines have no usable confidence values.")
            elif text_path.is_file():
                text = _read_text(text_path)
                page_base.update({
                    "extraction_method": "RAPIDOCR_TEXT_FALLBACK",
                    "text": text,
                    "lines": [
                        {"line_number": i, "text": line, "confidence": None,
                         "confidence_status": "REVIEW_REQUIRED", "bounding_box": None}
                        for i, line in enumerate(text.splitlines(), start=1) if line.strip()
                    ],
                    "content_type": _classify_page_content(text),
                    "confidence_status": "REVIEW_REQUIRED",
                    "status": "EXTRACTED_WITHOUT_CONFIDENCE" if text.strip() else "EMPTY_OCR_RESULT",
                })
                page_base["warnings"].append("OCR JSON is unavailable; confidence and bounding boxes cannot be verified.")
            else:
                page_base.update({
                    "extraction_method": "RAPIDOCR",
                    "status": "OCR_NOT_RUN",
                    "confidence_status": "REVIEW_REQUIRED",
                })
                page_base["warnings"].append(
                    "OCR output is missing. Run the existing OCR endpoint before building the unified extraction."
                )
        else:
            page_base["status"] = "UNSUPPORTED_PAGE_TYPE"
            page_base["warnings"].append(f"No extraction route is defined for page type {page_type}.")

        pages_out.append(page_base)

    if not pages_out:
        document_warnings.append("The manifest contains no usable page records.")

    statuses = [page["status"] for page in pages_out]
    if statuses and all(status == "EXTRACTED" for status in statuses):
        overall_status = "COMPLETED"
    elif any(status.startswith("EXTRACTED") for status in statuses):
        overall_status = "PARTIAL"
    else:
        overall_status = "INCOMPLETE"

    return {
        "schema_version": SCHEMA_VERSION,
        "document_id": str(uuid.UUID(str(document_id))),
        "source_document_type": manifest.get("original_document_type", "UNKNOWN"),
        "original_filename": manifest.get("original_filename"),
        "total_pages": len(pages_out),
        "extraction_status": overall_status,
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "pages": pages_out,
        "warnings": document_warnings,
        "clinical_use_notice": "Extracted text is not a verified clinical result. Confirm all values, units and reference intervals against the source document before interpretation.",
    }


def save_unified_extraction(
    document_id: str,
    processed_root: Path | str | None = None,
) -> dict[str, Any]:
    """Build and save unified_extraction.json alongside the page manifest."""
    root = Path(processed_root) if processed_root is not None else processed_dir()
    document_dir = _safe_document_dir(document_id, root)
    payload = build_unified_extraction(document_id, root)
    output_path = document_dir / "unified_extraction.json"
    temporary_path = output_path.with_suffix(".json.tmp")
    with temporary_path.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, ensure_ascii=False)
    temporary_path.replace(output_path)
    return payload
