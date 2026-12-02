"""Laboratory observation extraction (FR-EXT-01..10, FR-NORM-01..08).

Coordinate-aware table parsing (``table_layout``) plus normalization
(``normalizer``) for digital pages (PyMuPDF words) and scanned pages (RapidOCR
lines). This module is the single writer of ``structured_observations.json``
(amendment C contract, ``app/schemas/smart_report.py``).

Entry points:
- ``extract_observations(document_id)``: pipeline step after unified
  extraction; reads/writes ``<storage>/processed/<document_id>/``.
- ``extract_document(pdf_path)``: in-memory extraction of a PDF (no storage
  writes), used by tests, the scorer and the re-extraction script.
"""
from __future__ import annotations

import json
import logging
import uuid
from pathlib import Path
from typing import Any

from app.core.paths import processed_dir
from app.schemas.smart_report import PENDING_REVIEW, ProcessingWarning, warning
from app.services.observation_extraction.normalizer import (
    is_department,
    load_config,
    normalize_observation,
    unit_dimension,
)
from app.services.observation_extraction.table_layout import (
    RawRow,
    Token,
    default_is_department,
    parse_page_tables,
    restore_ocr_word_spacing,
    tokens_from_layout,
    tokens_from_ocr_lines,
)
from app.services.patient_metadata.header_fields import extract_header_fields

logger = logging.getLogger(__name__)

SCHEMA_VERSION = "2.0"
EXTRACTION_METHOD = "COORDINATE_TABLE"
DIGITAL_METHOD = "PYMUPDF_COORDINATES"
OCR_METHOD = "RAPIDOCR"
LOW_OCR_CONFIDENCE = 0.5
STAGE = "observation_extraction"


def page_tokens(page: dict[str, Any]) -> tuple[list[Token], str]:
    """Coordinate tokens of a unified-extraction page and the method that produced them."""
    if page.get("extraction_method") == "RAPIDOCR":
        return tokens_from_ocr_lines(page.get("lines") or []), OCR_METHOD
    layout = page.get("layout") or {}
    if layout.get("words"):
        return tokens_from_layout(layout), DIGITAL_METHOD
    return [], str(page.get("extraction_method") or "UNKNOWN")


def build_observation(row: RawRow, extraction_method: str) -> dict[str, Any]:
    name, result, reference = row.name, row.result, row.reference_range
    if extraction_method == OCR_METHOD:
        name = restore_ocr_word_spacing(name)
        result = restore_ocr_word_spacing(result)
        reference = restore_ocr_word_spacing(reference) if reference else reference
    norm = normalize_observation(
        name, result, row.unit, reference, row.section_path, method_column=row.method_column
    )
    return {
        "test_name": norm["normalized_test_name"] or name,
        "original_test_name": name,
        "result": result,
        "unit": row.unit,
        "reference_range": reference,
        "source_page": row.page_number,
        "extraction_method": extraction_method,
        "confidence": row.confidence,
        "source_bounding_boxes": row.boxes,
        "candidate_loinc_codes": norm["candidate_loinc_codes"],
        "loinc_code": norm["loinc_code"],
        "mapping_status": norm["mapping_status"],
        "review_status": PENDING_REVIEW,
        "source_line_numbers": row.line_numbers,
        "normalized_test_name": norm["normalized_test_name"],
        "method": norm["method"],
        "value_type": norm["value_type"],
        "specimen": norm["specimen"],
        "measurement_type": norm["measurement_type"],
        "section_path": list(row.section_path),
        "panel": norm["panel"],
        "aliases": norm["aliases"],
        "mapping_reason": norm["mapping_reason"],
        "range_comparison": norm["range_comparison"],
        # FR-EXT-12: the lab's printed (H)/(L), kept apart from the value.
        "lab_flag": row.flag,
    }


def _is_department_heading(text: str) -> bool:
    return default_is_department(text) or is_department(text, load_config())


def parse_pages(pages: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[ProcessingWarning]]:
    """Parse every page in order, carrying section context across pages."""
    observations: list[dict[str, Any]] = []
    warnings: list[ProcessingWarning] = []
    department, stack = None, []
    for page in sorted(pages, key=lambda p: int(p.get("page_number") or 0)):
        number = int(page.get("page_number") or 0)
        for message in page.get("warnings") or []:
            warnings.append(warning("unified_extraction", f"page {number}: {message}"))
        tokens, method = page_tokens(page)
        if not tokens:
            if (page.get("text") or "").strip() or page.get("lines"):
                warnings.append(warning(STAGE, f"page {number}: no coordinate data available; page not parsed"))
            continue
        try:
            parsed = parse_page_tables(
                tokens, number, previous_department=department, previous_stack=stack,
                is_department=_is_department_heading,
            )
        except Exception as exc:  # BR-SR-15: recorded, never silent
            logger.exception("Table parsing failed on page %s", number)
            warnings.append(warning(STAGE, f"page {number}: table parsing failed ({type(exc).__name__}: {exc})"))
            continue
        department, stack = parsed.department, parsed.section_stack
        warnings.extend(warning(STAGE, message) for message in parsed.warnings)
        if not parsed.header_found and page.get("content_type") == "CLINICAL_RESULTS":
            warnings.append(warning(STAGE, f"page {number}: no results-table header found; page not parsed"))
        for row in parsed.rows:
            observation = build_observation(row, method)
            if method == OCR_METHOD and observation["unit"] and unit_dimension(observation["unit"]) is None:
                warnings.append(warning(
                    STAGE,
                    f"page {number}: OCR unit '{observation['unit']}' for '{observation['original_test_name']}'"
                    " is not a recognised unit; verify against the source",
                ))
            confidence = observation["confidence"]
            if confidence is not None and confidence < LOW_OCR_CONFIDENCE:
                warnings.append(warning(
                    STAGE,
                    f"page {number}: '{observation['original_test_name']}' has low OCR confidence {confidence}",
                ))
            observations.append(observation)
    for message in warnings:
        logger.warning("%s: %s", message["stage"], message["message"])
    return observations, warnings


def parse_page(page: dict[str, Any]) -> list[dict[str, Any]]:
    """Observations of a single page (no cross-page section context)."""
    observations, _ = parse_pages([page])
    return observations


def build_payload(
    document_id: str | None,
    original_filename: str | None,
    pages: list[dict[str, Any]],
) -> dict[str, Any]:
    observations, warnings = parse_pages(pages)
    tokens_by_page = [page_tokens(page)[0] for page in sorted(pages, key=lambda p: int(p.get("page_number") or 0))]
    try:
        patient_metadata = extract_header_fields(tokens_by_page)
    except Exception as exc:  # BR-SR-15
        logger.exception("Header field extraction failed")
        warnings.append(warning("patient_metadata", f"header extraction failed ({type(exc).__name__}: {exc})"))
        patient_metadata = {}
    if not observations:
        warnings.append(warning(STAGE, "no laboratory observations were extracted"))
    return {
        "schema_version": SCHEMA_VERSION,
        "document_id": document_id,
        "original_filename": original_filename,
        "total_pages": len(pages),
        "total_observations": len(observations),
        "review_status": PENDING_REVIEW,
        "extraction_method": EXTRACTION_METHOD,
        "observations": observations,
        "processing_warnings": warnings,
        "patient_metadata": patient_metadata,
    }


# ---------------------------------------------------------------------------
# Storage-backed pipeline step
# ---------------------------------------------------------------------------

def _document_dir(document_id: str) -> Path:
    try:
        parsed = uuid.UUID(str(document_id))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("Invalid document ID; expected a UUID.") from exc
    root = processed_dir().resolve()
    document_dir = (root / str(parsed)).resolve()
    document_dir.relative_to(root)
    return document_dir


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    temporary.replace(path)


def write_structured_observations(document_id: str, payload: dict[str, Any]) -> Path:
    """The only writer of structured_observations.json; also merges the
    amendment C patient block into document_metadata.json."""
    document_dir = _document_dir(document_id)
    document_dir.mkdir(parents=True, exist_ok=True)
    target = document_dir / "structured_observations.json"
    _write_json(target, payload)

    metadata_path = document_dir / "document_metadata.json"
    metadata: dict[str, Any] = {}
    if metadata_path.is_file():
        with metadata_path.open("r", encoding="utf-8-sig") as handle:
            metadata = json.load(handle)
    patient = metadata.get("patient") if isinstance(metadata.get("patient"), dict) else {}
    patient.update(payload.get("patient_metadata") or {})
    metadata["patient"] = patient
    metadata.setdefault("document_id", document_id)
    _write_json(metadata_path, metadata)
    return target


def extract_observations(document_id: str) -> dict[str, Any]:
    """Load unified extraction, build structured observations and write them."""
    document_dir = _document_dir(document_id)
    input_path = document_dir / "unified_extraction.json"
    if not input_path.exists():
        raise FileNotFoundError(f"Unified extraction not found: {input_path}")
    with input_path.open("r", encoding="utf-8-sig") as handle:
        unified = json.load(handle)
    payload = build_payload(document_id, unified.get("original_filename"), unified.get("pages", []))
    write_structured_observations(document_id, payload)
    return payload


# ---------------------------------------------------------------------------
# In-memory extraction from a PDF
# ---------------------------------------------------------------------------

def read_pdf_pages(pdf_path: str | Path, *, ocr: bool = True) -> list[dict[str, Any]]:
    """Unified-extraction-shaped pages read straight from a PDF (no storage writes)."""
    import pymupdf

    from app.services.ingestion.page_processor import (
        RENDER_DPI,
        _classify_page_content,
        _extract_digital_layout,
        has_text_layer,
    )
    from app.services.ingestion.text_layer import read_text_layer

    pages: list[dict[str, Any]] = []
    document = pymupdf.open(str(pdf_path))
    try:
        for index, page in enumerate(document, start=1):
            # FR-EXT-11: decoded when shifted, OCRed when unusable; the warning says which.
            layer = read_text_layer(page)
            if layer.usable and has_text_layer(layer.text):
                pages.append({
                    "page_number": index,
                    "page_type": "DIGITAL_TEXT",
                    "extraction_method": "PYMUPDF",
                    "text": layer.text,
                    "layout": _extract_digital_layout(page, layer),
                    "content_type": _classify_page_content(layer.text),
                    "warnings": list(layer.warnings),
                })
                continue
            entry: dict[str, Any] = {
                "page_number": index,
                "page_type": "POTENTIALLY_SCANNED",
                "extraction_method": "RAPIDOCR",
                "text": "",
                "lines": [],
                "warnings": [] if layer.usable else list(layer.warnings),
            }
            if ocr:
                from app.services.ingestion.ocr_router import run_ocr_on_page

                try:
                    entry["lines"] = run_ocr_on_page(page, RENDER_DPI)
                    entry["text"] = "\n".join(line["text"] for line in entry["lines"])
                except Exception as exc:  # BR-SR-15
                    logger.exception("OCR failed on page %s", index)
                    entry["warnings"].append(f"OCR failed ({type(exc).__name__}: {exc})")
            else:
                entry["warnings"].append("page has no text layer and OCR was not requested")
            pages.append(entry)
    finally:
        document.close()
    return pages


def extract_document(
    pdf_path: str | Path, document_id: str | None = None, *, ocr: bool = True
) -> dict[str, Any]:
    """Extract observations and header fields from a PDF without touching storage."""
    pdf_path = Path(pdf_path)
    pages = read_pdf_pages(pdf_path, ocr=ocr)
    return build_payload(document_id, pdf_path.name, pages)
