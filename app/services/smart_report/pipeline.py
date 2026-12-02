"""The one original-lab-PDF to draft Smart Report service (FR-PDF-01).

Used by POST /api/v1/reports/generate-from-file and scripts/generate_smart_report.py
so both convert through the same stages:

    input checks -> ingest -> page processing -> OCR (only when needed)
    -> unified extraction -> observation extraction -> observation adapter
    -> RAG explanations -> <storage>/generated_reports/<doc_id>_smart_report_<variant>_draft.pdf
                           (one per requested variant, FR-VIS-02)
                           <storage>/generated_reports/<doc_id>_smart_report.json (written once)

Every rejection (FR-EXT-07) is raised before anything is written to
generated_reports/ (BR-SR-13). The service is synchronous; call it from a worker
thread (the endpoint uses run_in_threadpool), never from inside an event loop.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Iterable

import pymupdf

from app.services.report_generation.pdf_generator import (
    GENERATED_REPORT_MARKER,
    GENERATOR_NAME,
)
from app.services.report_generation.report_view import (
    DRAFT_BANNER,
    REPORT_STATUS,
    build_report_view,
    field_value,
    walk_results,
)
from app.services.report_generation.variants import render_variant, resolve_variants, variant_pdf_name

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[3]
GENERATED_REPORTS_DIRNAME = "generated_reports"
REPORT_SCHEMA_VERSION = "1.0"


class RejectionReason(str, Enum):
    NOT_A_PDF = "NOT_A_PDF"
    UNREADABLE_PDF = "UNREADABLE_PDF"
    GENERATED_SMART_REPORT = "GENERATED_SMART_REPORT"
    NO_OBSERVATIONS = "NO_OBSERVATIONS"
    INVALID_INPUT = "INVALID_INPUT"


class InputRejected(Exception):
    """The input is not an original laboratory PDF this pipeline can convert."""

    def __init__(self, reason: RejectionReason, message: str, stage: str = "input validation"):
        super().__init__(message)
        self.reason = reason
        self.message = message
        self.stage = stage

    @property
    def http_status(self) -> int:
        # OQ-SR-05 assumption: non-PDF input (including images) is 415.
        return 415 if self.reason is RejectionReason.NOT_A_PDF else 422


class PipelineStageError(Exception):
    """A stage failed on an accepted input. client_error marks input-caused failures."""

    def __init__(self, stage: str, message: str, *, client_error: bool):
        super().__init__(f"{stage}: {message}")
        self.stage = stage
        self.message = message
        self.client_error = client_error


@dataclass(frozen=True)
class SmartReportResult:
    document_id: str
    pdf_path: Path  # the first requested variant
    json_path: Path
    report: dict[str, Any]
    pdf_paths: dict[str, Path] = field(default_factory=dict)  # every rendered variant, by name


# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

def storage_root() -> Path:
    """Storage directory per amendment C (app/core/paths.py, owned by sr-extract)."""
    try:
        from app.core.paths import storage_dir
    except ImportError:
        # Until the paths module lands: same env override, resolved from the project root.
        override = os.getenv("SMART_REPORT_STORAGE_DIR")
        if not override:
            return PROJECT_ROOT / "storage"
        path = Path(override).expanduser()
        return path if path.is_absolute() else PROJECT_ROOT / path
    return Path(storage_dir())


def generated_reports_dir() -> Path:
    return storage_root() / GENERATED_REPORTS_DIRNAME


# ---------------------------------------------------------------------------
# FR-EXT-07 input checks (swap for sr-extract's detection helpers once merged)
# ---------------------------------------------------------------------------

_IMAGE_SIGNATURES = (
    b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"GIF87a", b"GIF89a", b"II*\x00", b"MM\x00*", b"BM",
)
_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".tif", ".tiff", ".bmp", ".heic"}

# OQ-SR-07 assumption: a generated report carries the metadata marker, or its
# first page carries the banner / title of this generator or its predecessors.
_GENERATED_TEXT_SIGNATURES: tuple[tuple[str, ...], ...] = (
    ("pending clinician review",),
    ("universal smart report generator",),
    ("smart health report", "draft"),
)


def _looks_like_image(header: bytes, suffix: str) -> bool:
    if header.startswith(_IMAGE_SIGNATURES):
        return True
    if header[:4] == b"RIFF" and header[8:12] == b"WEBP":
        return True
    return suffix.lower() in _IMAGE_SUFFIXES


def is_generated_smart_report(document: pymupdf.Document) -> bool:
    """True when the PDF is a Smart Report produced by this system."""
    metadata = document.metadata or {}
    stamped = " ".join(
        str(metadata.get(key) or "") for key in ("subject", "keywords", "creator", "author")
    ).lower()
    if GENERATED_REPORT_MARKER in stamped or GENERATOR_NAME.lower() in stamped:
        return True
    if document.page_count == 0:
        return False
    first_page = " ".join(document[0].get_text("text").lower().split())
    return any(all(term in first_page for term in signature) for signature in _GENERATED_TEXT_SIGNATURES)


def check_input(path: Path) -> None:
    """Reject non-PDF, unreadable and previously generated inputs (FR-EXT-07)."""
    with path.open("rb") as handle:
        header = handle.read(16)
    if not header.startswith(b"%PDF-"):
        if _looks_like_image(header, path.suffix):
            raise InputRejected(
                RejectionReason.NOT_A_PDF,
                "Images are not accepted. Upload the original laboratory report as a PDF.",
            )
        raise InputRejected(
            RejectionReason.NOT_A_PDF,
            "The file is not a PDF. Upload the original laboratory report as a PDF.",
        )

    try:
        document = pymupdf.open(path)
    except Exception as exc:
        raise InputRejected(
            RejectionReason.UNREADABLE_PDF,
            "The PDF could not be opened. It may be damaged or incomplete.",
        ) from exc
    try:
        if document.needs_pass or document.is_encrypted:
            raise InputRejected(
                RejectionReason.UNREADABLE_PDF,
                "The PDF is password-protected. Upload an unprotected copy of the laboratory report.",
            )
        if document.page_count == 0:
            raise InputRejected(RejectionReason.UNREADABLE_PDF, "The PDF contains no pages.")
        if is_generated_smart_report(document):
            raise InputRejected(
                RejectionReason.GENERATED_SMART_REPORT,
                "This PDF is a Smart Report generated by this system. "
                "Upload the original laboratory report instead.",
            )
    finally:
        document.close()


# ---------------------------------------------------------------------------
# Stages
# ---------------------------------------------------------------------------

def _run_stage(stage: str, func: Callable[..., Any], *args: Any) -> Any:
    """Run one stage; failures become PipelineStageError and are logged (BR-SR-15)."""
    try:
        return func(*args)
    except (InputRejected, PipelineStageError):
        raise
    except (ValueError, FileNotFoundError) as exc:
        logger.warning("Smart Report stage %r failed: %s", stage, exc)
        raise PipelineStageError(stage, str(exc), client_error=True) from exc
    except Exception as exc:
        logger.exception("Smart Report stage %r failed", stage)
        raise PipelineStageError(stage, f"{type(exc).__name__}: {exc}", client_error=False) from exc


class _LocalUpload:
    """The part of starlette's UploadFile that ingest_document reads."""

    def __init__(self, path: Path, filename: str):
        self.filename = filename
        self._handle = path.open("rb")

    async def read(self, size: int = -1) -> bytes:
        return self._handle.read(size)

    async def close(self) -> None:
        self._handle.close()


def _pdf_filename(original_filename: str) -> str:
    """Ingestion routes by extension; the bytes were already checked to be a PDF."""
    name = Path(original_filename).name or "laboratory_report.pdf"
    if Path(name).suffix.lower() != ".pdf":
        name = f"{Path(name).stem or 'laboratory_report'}.pdf"
    return name


def _ingest(path: Path, original_filename: str) -> dict[str, Any]:
    from app.services.ingestion.document_ingestion import ingest_document

    upload = _LocalUpload(path, _pdf_filename(original_filename))
    try:
        return asyncio.run(ingest_document(upload))
    except ValueError as exc:
        # Size/page limits and signature checks of the ingestion stage.
        raise InputRejected(RejectionReason.INVALID_INPUT, str(exc), stage="document ingestion") from exc
    finally:
        upload._handle.close()


def _process_pages(document_id: str) -> dict[str, Any]:
    from app.services.ingestion.page_processor import process_document

    manifest = process_document(document_id)
    if not manifest.get("pages"):
        raise ValueError("No pages were found in the uploaded document.")
    return manifest


def _run_ocr_if_needed(document_id: str, manifest: dict[str, Any]) -> None:
    if not any(page.get("ocr_required") for page in manifest.get("pages", [])):
        return
    from app.services.ingestion.ocr_router import process_ocr_document

    summary = process_ocr_document(document_id)
    if summary.get("failed_pages", 0) > 0:
        raise ValueError(
            f"OCR failed on {summary['failed_pages']} page(s). "
            "Inspect the OCR summary before generating the report."
        )


def _unified_extraction(document_id: str) -> None:
    from app.services.unified_extraction.adapter import save_unified_extraction

    payload = save_unified_extraction(document_id)
    if payload.get("extraction_status") != "COMPLETED":
        raise ValueError(
            f"Document extraction is incomplete (status {payload.get('extraction_status')}). "
            f"Warnings: {payload.get('warnings', [])}"
        )


def _extract_observations(document_id: str) -> dict[str, Any]:
    from app.services.observation_extraction.parser import extract_observations

    return extract_observations(document_id)


# Amendment C patient block keys of document_metadata.json.
PATIENT_KEYS = (
    "patient_name", "patient_id", "age", "age_unit", "sex", "report_date",
    "registered_datetime", "collected_datetime", "reported_datetime",
    "referred_by", "laboratory_name",
)
# document_metadata.json schema 1.1 locations, read only when the amendment C key is absent.
_LEGACY_PATIENT_FIELDS = {
    "patient_name": ("patient", "name"),
    "age": ("patient", "age_as_printed"),
    "sex": ("patient", "gender"),
    "registered_datetime": ("report", "registered_datetime_as_printed"),
    "collected_datetime": ("report", "sample_collected_datetime_as_printed"),
    "referred_by": ("report", "referring_provider"),
}


def patient_metadata_from_document(document_metadata: dict[str, Any]) -> dict[str, Any]:
    """Flatten the source-extracted patient block; nothing is inferred (FR-EXT-06)."""
    patient = document_metadata.get("patient") or {}
    metadata = {key: field_value(patient.get(key)) for key in PATIENT_KEYS}
    for key, (block, legacy_key) in _LEGACY_PATIENT_FIELDS.items():
        if metadata[key] is None:
            metadata[key] = field_value((document_metadata.get(block) or {}).get(legacy_key))
    if metadata["patient_id"] is None:
        pid_no = field_value(patient.get("pid_no"))
        if pid_no is not None:
            metadata["pid_no"] = pid_no
    return metadata


def _patient_metadata(manifest: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, str]]]:
    path = manifest.get("document_metadata_file")
    if not path or not Path(path).is_file():
        return {}, [_warning("patient metadata", "Patient details could not be read: document metadata was not produced.")]
    with Path(path).open("r", encoding="utf-8-sig") as handle:
        return patient_metadata_from_document(json.load(handle)), []


def _build_payload(extraction: dict[str, Any], patient_metadata: dict[str, Any]) -> dict[str, Any]:
    from app.services.smart_report.observation_adapter import build_report_payload_from_observations

    return build_report_payload_from_observations(extraction, patient_metadata=patient_metadata)


# Amendment C observation keys carried onto each report result for display.
OBSERVATION_KEYS = (
    "test_name", "original_test_name", "normalized_test_name", "method", "result", "unit",
    "reference_range", "value_type", "specimen", "measurement_type", "section_path", "panel",
    "aliases", "mapping_status", "mapping_reason", "range_comparison", "source_page",
    "loinc_code", "candidate_loinc_codes",
)


def _observation_key(page: Any, name: Any, value: Any) -> tuple[str, str, str]:
    return (str(page), str(name or "").strip(), str(value or "").strip())


def attach_observation_records(payload: dict[str, Any], observations: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Attach each extracted observation's amendment C fields to its report result.

    The adapter emits one result per observation in extraction order; that
    pairing is used when every pair agrees on name and value, otherwise results
    are matched on (page, name, value). Returns warnings for unmatched results.
    """
    results = walk_results(payload.get("hierarchy") or {})
    records = [
        {key: observation[key] for key in OBSERVATION_KEYS if key in observation}
        for observation in observations if isinstance(observation, dict)
    ]

    def agrees(result: dict[str, Any], record: dict[str, Any]) -> bool:
        semantic = result.get("semantic_values") or {}
        names = {record.get("original_test_name"), record.get("test_name")}
        return semantic.get("test_name") in names and semantic.get("result_value") == record.get("result")

    if len(results) == len(records) and all(map(agrees, results, records)):
        pairs = list(zip(results, records))
    else:
        queue: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
        for record in records:
            for name in dict.fromkeys((record.get("original_test_name"), record.get("test_name"))):
                queue.setdefault(_observation_key(record.get("source_page"), name, record.get("result")), []).append(record)
        pairs, used = [], set()
        for result in results:
            semantic = result.get("semantic_values") or {}
            source = result.get("source_values") or {}
            key = _observation_key(source.get("source_page"), semantic.get("test_name"), semantic.get("result_value"))
            candidates = [record for record in queue.get(key, []) if id(record) not in used]
            if candidates:
                used.add(id(candidates[0]))
                pairs.append((result, candidates[0]))

    warnings = []
    paired = {id(result) for result, _ in pairs}
    for result, record in pairs:
        result.setdefault("observation", record)
    unpaired = sum(id(result) not in paired for result in results)
    if unpaired:
        warnings.append(_warning(
            "report payload construction",
            f"{unpaired} result(s) could not be linked to their extracted observation record; "
            "their panel and normal/abnormal status are not shown.",
        ))
    return warnings


def _explanation_input(payload: dict[str, Any]) -> dict[str, Any]:
    """Copy of the payload with patient identifiers removed (BR-SR-08)."""
    sanitized = deepcopy(payload)
    sanitized["patient_metadata"] = {}
    sanitized["source_document"] = {
        "document_id": (payload.get("source_document") or {}).get("document_id"),
    }
    for result in walk_results(sanitized.get("hierarchy") or {}):
        source = result.get("source_values")
        if isinstance(source, dict):
            # Upload filenames often carry the patient's name.
            source.pop("original_filename", None)
    return sanitized


def _attach_explanations(payload: dict[str, Any]) -> list[dict[str, str]]:
    """Attach explanation records; an unavailable service never blocks the report (OQ-SR-06)."""
    try:
        from app.services.smart_report.generation.rag_report_integration import attach_rag_explanations

        explained = attach_rag_explanations(_explanation_input(payload))
    except Exception as exc:
        logger.exception("Smart Report explanation stage failed")
        payload["test_explanations"] = []
        payload["explanation_generation"] = {"status": "FAILED", "error": f"{type(exc).__name__}: {exc}"}
        return [_warning(
            "explanations",
            "Explanations could not be generated "
            f"({type(exc).__name__}). Every result is shown without an explanation.",
        )]

    payload["test_explanations"] = explained.get("test_explanations") or []
    payload["explanation_generation"] = explained.get("explanation_generation")
    # FR-EXP-02: panel intros travel with the payload so every variant can show them.
    payload["panel_intros"] = explained.get("panel_intros") or {}
    return _as_warnings(explained.get("processing_warnings"), "explanations")


def _warning(stage: str, message: str) -> dict[str, str]:
    return {"stage": stage, "message": message}


def _as_warnings(items: Any, default_stage: str) -> list[dict[str, str]]:
    warnings = []
    for item in items or []:
        if isinstance(item, dict) and item.get("message"):
            warnings.append(_warning(str(item.get("stage") or default_stage), str(item["message"])))
        elif isinstance(item, str) and item.strip():
            warnings.append(_warning(default_stage, item.strip()))
    return warnings


def _coverage_warning(view: dict[str, Any]) -> list[dict[str, str]]:
    overview = view["overview"]
    missing = overview["explanation_unavailable"] + overview["safety_blocked"]
    if not missing:
        return []
    return [_warning(
        "knowledge coverage",
        f"{missing} of {overview['total_observations']} results have no explanation because no "
        "relevant medical knowledge was found, the explanation was withheld by a safety check, "
        "or the explanation service was unavailable. These results need clinician review.",
    )]


# ---------------------------------------------------------------------------
# Outputs (FR-PDF-07)
# ---------------------------------------------------------------------------

def _report_document(
    payload: dict[str, Any],
    view: dict[str, Any],
    ingest_metadata: dict[str, Any],
    pdf_paths: dict[str, Path],
    json_path: Path,
) -> dict[str, Any]:
    first_pdf = next(iter(pdf_paths.values()))
    return {
        "schema_version": REPORT_SCHEMA_VERSION,
        "generated_report_marker": GENERATED_REPORT_MARKER,
        "report_status": REPORT_STATUS,
        "release_approved": False,
        "banner": DRAFT_BANNER,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "document_id": ingest_metadata["document_id"],
        "source_document": {
            "original_filename": ingest_metadata.get("original_filename"),
            "sha256": ingest_metadata.get("sha256"),
            "document_type": ingest_metadata.get("document_type"),
            "page_count": (ingest_metadata.get("inspection") or {}).get("page_count"),
        },
        "patient_metadata": payload.get("patient_metadata") or {},
        "overview": view["overview"],
        "panels": [{"name": panel["name"], "observations": panel["rows"]} for panel in view["panels"]],
        "processing_warnings": view["warnings"],
        "explanations_requested": payload.get("explanations_requested", False),
        "explanation_generation": payload.get("explanation_generation"),
        "test_explanations": payload.get("test_explanations") or [],
        "panel_intros": payload.get("panel_intros") or {},
        "outputs": {
            "pdf": str(first_pdf),
            "json": str(json_path),
            "variants": {name: str(path) for name, path in pdf_paths.items()},
        },
    }


def _partial(path: Path) -> Path:
    return path.with_name(path.name + ".partial")


def _write_outputs(
    payload: dict[str, Any], ingest_metadata: dict[str, Any], variants: tuple[str, ...]
) -> SmartReportResult:
    """Write one PDF per variant and the JSON once; nothing is left behind half-written."""
    document_id = ingest_metadata["document_id"]
    output_dir = generated_reports_dir()
    output_dir.mkdir(parents=True, exist_ok=True)
    pdf_paths = {name: output_dir / variant_pdf_name(document_id, name) for name in variants}
    json_path = output_dir / f"{document_id}_smart_report.json"
    partials = [_partial(path) for path in (*pdf_paths.values(), json_path)]

    try:
        for name, path in pdf_paths.items():
            render_variant(payload, _partial(path), name)
        report = _report_document(payload, build_report_view(payload), ingest_metadata, pdf_paths, json_path)
        _partial(json_path).write_text(json.dumps(report, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
        for path in (*pdf_paths.values(), json_path):
            _partial(path).replace(path)
    except Exception:
        for partial in partials:
            partial.unlink(missing_ok=True)
        raise
    first_pdf = next(iter(pdf_paths.values()))
    return SmartReportResult(document_id, first_pdf, json_path, report, pdf_paths)


# ---------------------------------------------------------------------------
# Service entry point
# ---------------------------------------------------------------------------

def generate_smart_report(
    source_pdf: str | Path,
    *,
    original_filename: str | None = None,
    include_explanations: bool = True,
    variants: str | Iterable[str] | None = None,
) -> SmartReportResult:
    """Convert one original laboratory PDF into draft Smart Report PDF(s) + JSON.

    `variants` is one variant name, several, or "all" (FR-VIS-02); default classic.
    Raises ValueError for an unknown variant before any work is done, InputRejected
    (no report written) or PipelineStageError.
    """
    selected = resolve_variants(variants)
    source = Path(source_pdf)
    if not source.is_file():
        raise FileNotFoundError(f"Input file not found: {source}")

    check_input(source)
    ingest_metadata = _run_stage("document ingestion", _ingest, source, original_filename or source.name)
    document_id = ingest_metadata["document_id"]
    logger.info("Smart Report: ingested %s as %s", source.name, document_id)

    manifest = _run_stage("page processing", _process_pages, document_id)
    _run_stage("OCR processing", _run_ocr_if_needed, document_id, manifest)
    _run_stage("unified extraction", _unified_extraction, document_id)
    extraction = _run_stage("observation extraction", _extract_observations, document_id)
    observations = [item for item in extraction.get("observations") or [] if isinstance(item, dict)]
    if not observations:
        raise InputRejected(
            RejectionReason.NO_OBSERVATIONS,
            "No laboratory observations were found in this PDF. It may not be a laboratory "
            "report, or its layout is not supported yet.",
            stage="observation extraction",
        )

    warnings = _as_warnings(extraction.get("processing_warnings"), "extraction")
    patient_metadata, patient_warnings = _run_stage("patient metadata", _patient_metadata, manifest)
    warnings += patient_warnings

    payload = _run_stage("report payload construction", _build_payload, extraction, patient_metadata)
    warnings += attach_observation_records(payload, observations)

    payload["explanations_requested"] = include_explanations
    if include_explanations:
        warnings += _attach_explanations(payload)
    else:
        # Said once for the whole report instead of on every result row.
        warnings.append(_warning(
            "explanations",
            "Explanations were switched off for this run, so no result has an explanation.",
        ))

    payload["processing_warnings"] = warnings
    payload["processing_warnings"] += _coverage_warning(build_report_view(payload))
    # BR-SR-01: this workflow can never mark a report approved or released.
    payload["report_status"] = REPORT_STATUS
    payload["release_approved"] = False

    result = _run_stage("PDF generation", _write_outputs, payload, ingest_metadata, selected)
    for warning in payload["processing_warnings"]:
        logger.warning("Smart Report %s [%s]: %s", document_id, warning["stage"], warning["message"])
    logger.info("Smart Report: wrote %s", result.pdf_path)
    return result
