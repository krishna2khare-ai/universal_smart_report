from __future__ import annotations

import os
import json
import logging
import shutil
import tempfile
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, UploadFile, File, Form
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

from app.services.report_generation.pdf_generator import generate_report_pdf


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/reports", tags=["Reports"])


class ReportPDFRequest(BaseModel):
    report_payload: dict[str, Any] = Field(
        ...,
        description="The report_payload object returned by the validated report-data workflow.",
    )
    include_test_explanations: bool = Field(
        default=False,
        description=(
            "Generate draft MedlinePlus explanations for each test using the "
            "existing ChromaDB knowledge base. Includes pending-review content "
            "for internal review only; the resulting PDF is not clinically released."
        ),
    )


def _remove_temp_file(path: str) -> None:
    try:
        os.remove(path)
    except FileNotFoundError:
        pass


# Mirrors document_ingestion.MAX_FILE_SIZE; ingestion re-checks it.
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
UPLOAD_CHUNK_BYTES = 1024 * 1024


async def _save_upload(upload: UploadFile, target: Path) -> None:
    """Stream the upload to disk, refusing anything above the ingestion limit."""
    total = 0
    with target.open("wb") as handle:
        while chunk := await upload.read(UPLOAD_CHUNK_BYTES):
            total += len(chunk)
            if total > MAX_UPLOAD_BYTES:
                raise ValueError("File exceeds the 25 MB upload limit.")
            handle.write(chunk)
    if total == 0:
        raise ValueError("Uploaded file is empty.")


def _download_name(original_filename: str | None, variant: str = "classic") -> str:
    stem = Path(original_filename or "").stem or "laboratory_report"
    if variant == "classic":
        return f"{stem}_smart_report_draft.pdf"
    return f"{stem}_smart_report_{variant}_draft.pdf"


@router.post(
    "/generate-from-file",
    summary="Upload an original laboratory PDF and generate a draft Smart Report PDF",
)
async def generate_from_file(
    file: UploadFile = File(...),
    include_test_explanations: bool = Form(True),
    variant: str = Form("classic"),
):
    """
    End-to-end file-based report generation through the shared Smart Report
    pipeline (app/services/smart_report/pipeline.py), the same service used by
    scripts/generate_smart_report.py.

    Images, unreadable PDFs, previously generated Smart Reports and PDFs with no
    laboratory observations are rejected before any report is written. The
    PDF and its JSON payload are kept under <storage>/generated_reports/.
    `variant` picks the report design (FR-VIS-02): classic, clinic,
    health-picture or vivid; one variant per request.
    """
    from app.services.report_generation.variants import VARIANT_NAMES
    from app.services.smart_report import pipeline

    variant = (variant or "classic").strip().lower()
    if variant not in VARIANT_NAMES:
        raise HTTPException(
            status_code=422,
            detail={
                "stage": "input validation",
                "reason": "INVALID_INPUT",
                "message": f"Unknown report variant. Choose one of: {', '.join(VARIANT_NAMES)}.",
            },
        )

    upload_dir = Path(tempfile.mkdtemp(prefix="smart_report_upload_"))
    upload_path = upload_dir / ("upload" + Path(file.filename or "").suffix.lower()[:10])
    try:
        try:
            await _save_upload(file, upload_path)
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail={"stage": "upload", "reason": "INVALID_INPUT", "message": str(exc)},
            ) from exc

        result = await run_in_threadpool(
            pipeline.generate_smart_report,
            upload_path,
            original_filename=file.filename or upload_path.name,
            include_explanations=include_test_explanations,
            variants=variant,
        )

    except pipeline.InputRejected as exc:
        raise HTTPException(
            status_code=exc.http_status,
            detail={"stage": exc.stage, "reason": exc.reason.value, "message": exc.message},
        ) from exc

    except pipeline.PipelineStageError as exc:
        if exc.client_error:
            raise HTTPException(
                status_code=422,
                detail={"stage": exc.stage, "message": exc.message},
            ) from exc
        raise HTTPException(
            status_code=500,
            detail={
                "stage": exc.stage,
                "message": "An internal error occurred during report generation. "
                           "Check the server log for details.",
            },
        ) from exc

    except HTTPException:
        raise

    except Exception as exc:
        logger.exception("File-to-PDF generation failed")
        raise HTTPException(
            status_code=500,
            detail={
                "stage": "report generation",
                "message": "An internal error occurred during report generation. "
                           "Check the server log for details.",
            },
        ) from exc

    finally:
        shutil.rmtree(upload_dir, ignore_errors=True)
        await file.close()

    return FileResponse(
        path=result.pdf_path,
        media_type="application/pdf",
        filename=_download_name(file.filename, variant),
        headers={"X-Smart-Report-Document-Id": result.document_id},
    )


@router.post("/generate-pdf", summary="Generate a draft PDF from validated report data")
def generate_pdf_endpoint(request: ReportPDFRequest):
    """
    Generate a PDF from an already assembled report payload.

    This endpoint does not retrieve patient records or approve/release reports.
    Protect it with administrator authentication before deployment.
    """
    payload = request.report_payload

    if not isinstance(payload, dict) or not payload:
        raise HTTPException(status_code=422, detail="report_payload must be a non-empty JSON object.")

    # Do not allow an approved/released status to be represented as released
    # by this draft-only generator.
    if payload.get("release_approved") is True:
        raise HTTPException(
            status_code=409,
            detail="This generator creates draft PDFs only; clinical release is not supported.",
        )

    if request.include_test_explanations:
        from app.services.smart_report.generation.rag_report_integration import (
            attach_rag_explanations,
        )
        payload = attach_rag_explanations(payload)

    file_descriptor, temp_path = tempfile.mkstemp(
        prefix="smart_report_",
        suffix=".pdf",
    )
    os.close(file_descriptor)

    try:
        generate_report_pdf(payload, Path(temp_path))
    except Exception as exc:
        _remove_temp_file(temp_path)
        raise HTTPException(
            status_code=422,
            detail=f"Unable to generate PDF from the supplied report payload: {exc}",
        ) from exc

    return FileResponse(
        path=temp_path,
        media_type="application/pdf",
        filename="universal_smart_report_draft.pdf",
        background=BackgroundTask(_remove_temp_file, temp_path),
    )


# ---------------------------------------------------------------------
# End-to-end source-to-PDF workflow
# ---------------------------------------------------------------------

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.schemas.patient_retrieval import PatientRetrievalRequest
from app.schemas.source import DatabaseConnectionRequest
from app.connectors.connection_factory import create_database_engine
from app.services.schema_discovery.inspector import discover_database_schema
from app.services.schema_discovery.semantic_profiler import profile_database_schema
from app.services.catalogue_adapters.sqlserver_catalogue_adapter import (
    load_catalogue_records,
    annotate_result_profile_hints,
    SOLAR_DB_CODE_RULE,
)
from app.services.relationship_validation.hierarchy_analyzer import analyze_catalogue_hierarchy
from app.services.patient_retrieval.retriever import retrieve_patient_data
from app.services.patient_retrieval.result_hierarchy_integrator import build_report_payload
from app.services.catalogue_adapters.catalogue_gap_analyzer import diagnose_catalogue_gaps
from app.services.result_validation.validator import validate_report_hierarchy
from app.api.catalogue import load_ucum_unit_codes


def _assemble_source_report_payload(request: PatientRetrievalRequest) -> dict[str, Any]:
    """
    Reuse the same discovery, retrieval, hierarchy, integration and
    validation services as POST /api/v1/sources/report-data.
    """
    engine = None
    try:
        engine = create_database_engine(request.connection)

        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))

        schema_report = discover_database_schema(
            engine=engine,
            schema_name=request.connection.schema_name,
        )
        profiling_report = profile_database_schema(schema_report)

        catalogue_report = load_catalogue_records(
            engine=engine,
            profiling_report=profiling_report,
            # The Solar 4/6/8-digit rule is validated only for SQL Server.
            # MySQL/PostgreSQL are read for a safe catalogue preview first.
            rule=SOLAR_DB_CODE_RULE if engine.dialect.name == "mssql" else None,
        )

        if catalogue_report.get("status") == "REVIEW_REQUIRED" or not catalogue_report.get("records"):
            raise HTTPException(
                status_code=409,
                detail={
                    "message": "Catalogue selection requires review.",
                    "catalogue_status": catalogue_report.get("status"),
                    "summary": catalogue_report.get("summary", {}),
                    "review_required": catalogue_report.get("review_required", []),
                    "catalogue_candidates": catalogue_report.get("catalogue_candidates", []),
                    "notice": catalogue_report.get("notice"),
                    
                },
            )

        if engine.dialect.name != "mssql":
            # Do not invent a hierarchy for another database. Return a bounded
            # code/name sample so its real structure can be reviewed first.
            preview = [
                {"code": item.get("code"), "name": item.get("name")}
                for item in catalogue_report.get("records", [])[:100]
            ]
            raise HTTPException(
                status_code=409,
                detail={
                    "message": (
                        "Catalogue discovery succeeded, but no hierarchy rule "
                        "is configured for this database engine. Review the "
                        "catalogue preview before generating patient reports."
                    ),
                    "database_engine": engine.dialect.name,
                    "catalogue_object": catalogue_report.get("catalogue_object"),
                    "summary": catalogue_report.get("summary"),
                    "catalogue_preview": preview,
                    "review_required": catalogue_report.get("review_required", []),
                },
            )

        hierarchy_report = analyze_catalogue_hierarchy(
            catalogue_records=catalogue_report["records"],
            results=[],
        )

        retrieval_report = retrieve_patient_data(
            engine=engine,
            profiling_report=profiling_report,
            patient_identifier=request.patient_identifier,
            max_records=request.max_records,
        )

        if not retrieval_report.get("found"):
            raise HTTPException(
                status_code=404,
                detail="No matching patient record was found.",
            )

        # Apply the SQL Server adapter's validated 4/6/8-digit hierarchy
        # convention as a profile hint. The integrator still requires exact
        # patient + order/case evidence before attaching an unknown result.
        known_profile_codes = {
            str(item.get("code")).strip()
            for item in hierarchy_report.get("profiles", [])
            if isinstance(item, dict) and item.get("code") is not None
        }
        annotate_result_profile_hints(retrieval_report, known_profile_codes)

        # Keep this diagnostic step consistent with the report-data endpoint.
        diagnose_catalogue_gaps(
            engine=engine,
            profiling_report=profiling_report,
            catalogue_report=catalogue_report,
            retrieval_report=retrieval_report,
        )

        patient = retrieval_report.get("patient") or {}
        semantic = patient.get("semantic_values")
        semantic = semantic if isinstance(semantic, dict) else {}

        patient_metadata = {
            key: semantic.get(key)
            for key in ("patient_name", "age", "sex")
            if semantic.get(key) is not None
        }

        payload = build_report_payload(
            hierarchy_report=hierarchy_report,
            retrieval_report=retrieval_report,
            patient_metadata=patient_metadata,
        )

        known_unit_codes = load_ucum_unit_codes()
        payload["hierarchy"] = validate_report_hierarchy(
            payload["hierarchy"],
            patient_metadata=payload.get("patient_metadata", {}),
            known_unit_codes=known_unit_codes,
        )
        payload["result_validation"] = payload["hierarchy"].get(
            "result_validation", {}
        )

        # This route always creates an unapproved draft.
        payload["release_approved"] = False
        payload["report_status"] = "DRAFT_PENDING_REVIEW"
        return payload

    finally:
        if engine is not None:
            engine.dispose()


@router.post(
    "/generate-from-source",
    summary="Retrieve, validate and generate a draft PDF in one request",
    response_class=FileResponse,
)
def generate_pdf_from_source(
    request: PatientRetrievalRequest,
    include_test_explanations: bool = False,
):
    """
    End-to-end admin workflow:
    connect to source -> discover -> retrieve -> assemble hierarchy ->
    validate -> generate a draft PDF.

    Source database access remains read-only. The endpoint does not
    diagnose, approve or release reports.
    """
    try:
        payload = _assemble_source_report_payload(request)
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except SQLAlchemyError as exc:
        import logging

        logging.exception(
        "SQLAlchemy failure in /api/v1/reports/generate-from-source"
        )

        raise HTTPException(
            status_code=502,
            detail=(
            "Database connection or report assembly failed. "
            "Check the server logs for the underlying exception."
            ),
        ) from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=500,
            detail="A required reference catalogue file is missing from the application.",
        ) from exc
    except Exception as exc:
        import logging
        logging.exception("Unexpected error during generate-from-source")
        raise HTTPException(
            status_code=500,
            detail=(
                "An internal error occurred while assembling the report. "
                "Check the server terminal for the traceback."
            ),
        ) from exc

    if include_test_explanations:
        from app.services.smart_report.generation.rag_report_integration import (
            attach_rag_explanations,
        )
        payload = attach_rag_explanations(payload)

    file_descriptor, temp_path = tempfile.mkstemp(
        prefix="smart_report_source_",
        suffix=".pdf",
    )
    os.close(file_descriptor)

    try:
        generate_report_pdf(payload, Path(temp_path))
    except Exception as exc:
        _remove_temp_file(temp_path)
        raise HTTPException(
            status_code=422,
            detail=f"Unable to generate the draft PDF: {exc}",
        ) from exc

    return FileResponse(
        path=temp_path,
        media_type="application/pdf",
        filename="universal_smart_report_draft.pdf",
        background=BackgroundTask(_remove_temp_file, temp_path),
    )


# ---------------------------------------------------------------------
# Validation diagnostics (JSON)
# ---------------------------------------------------------------------

def _collect_validation_details(report_payload: dict[str, Any]) -> dict[str, Any]:
    """Flatten validated hierarchy results and expose their exact issue codes."""
    hierarchy = report_payload.get("hierarchy")
    if not isinstance(hierarchy, dict):
        hierarchy = {}

    all_results: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()

    def walk(node: Any, inherited_profile: dict[str, Any] | None = None) -> None:
        if not isinstance(node, dict):
            return

        current_profile = inherited_profile
        if "code" in node and any(
            key in node for key in ("tests", "source_defined_tests")
        ):
            current_profile = {
                "code": node.get("code"),
                "name": node.get("name"),
            }

        results = node.get("results")
        if isinstance(results, list):
            for record in results:
                if not isinstance(record, dict):
                    continue
                identity = record.get("integration_identity")
                if identity is not None and str(identity).strip():
                    dedupe_key = ("integration", str(identity))
                else:
                    # Fallback based on stable source identifiers and values.
                    source = record.get("source_values") or {}
                    semantic = record.get("semantic_values") or {}
                    dedupe_key = (
                        "fallback",
                        json.dumps(
                            {
                                "source": source,
                                "test_code": semantic.get("test_code"),
                                "result_value": semantic.get("result_value"),
                                "unit": semantic.get("unit"),
                            },
                            sort_keys=True,
                            default=str,
                        ),
                    )
                if dedupe_key in seen:
                    continue
                seen.add(dedupe_key)

                semantic = record.get("semantic_values")
                semantic = semantic if isinstance(semantic, dict) else {}
                validation = record.get("validation")
                validation = validation if isinstance(validation, dict) else {}
                checks = validation.get("checks")
                checks = checks if isinstance(checks, dict) else {}
                source_flags = checks.get("source_abnormal_flags")
                source_flags = source_flags if isinstance(source_flags, dict) else {}
                range_check = checks.get("range_comparison")
                range_check = range_check if isinstance(range_check, dict) else {}
                issues = validation.get("issues")
                issues = issues if isinstance(issues, list) else []

                item = {
                    "test_name": semantic.get("test_name") or node.get("name"),
                    "test_code": semantic.get("test_code") or node.get("code"),
                    "result_value": semantic.get("result_value"),
                    "unit": semantic.get("unit"),
                    "reference_range": semantic.get("reference_range"),
                    "profile": current_profile,
                    "validation_status": validation.get("status"),
                    "issues": issues,
                    "checks": {
                        "result_absence": checks.get("result_absence"),
                        "result_format": checks.get("result_format"),
                        "unit": checks.get("unit"),
                        "range_comparison": range_check,
                        "source_abnormal_flags": source_flags,
                        "reference_ranges": checks.get("reference_ranges"),
                        "demographic_context": checks.get("demographic_context"),
                    },
                }
                all_results.append(item)

        for child_key in ("tests", "subtests", "source_defined_tests"):
            children = node.get(child_key)
            if isinstance(children, list):
                for child in children:
                    walk(child, current_profile)

    for root_key in (
        "canonical_tests",
        "canonical_subtests",
        "standalone_tests",
        "profiles",
    ):
        roots = hierarchy.get(root_key)
        if isinstance(roots, list):
            for node in roots:
                walk(node)

    issues = []
    for result in all_results:
        for issue in result["issues"]:
            issues.append({
                "test_name": result["test_name"],
                "test_code": result["test_code"],
                "result_value": result["result_value"],
                "unit": result["unit"],
                "profile": result["profile"],
                **(issue if isinstance(issue, dict) else {"detail": str(issue)}),
            })

    summary = hierarchy.get("result_validation")
    summary = summary if isinstance(summary, dict) else {}

    return {
        "report_status": report_payload.get("report_status", "DRAFT_PENDING_REVIEW"),
        "release_approved": False,
        "summary": summary,
        "results_returned": len(all_results),
        "issue_records_returned": len(issues),
        "issues": issues,
        "results": all_results,
        "note": (
            "Diagnostic output from the existing validator. Source values and "
            "source flags are preserved. Range comparisons are data checks, "
            "not clinical interpretations."
        ),
    }


@router.post(
    "/validation-details",
    summary="Return detailed validation issues as JSON without generating a PDF",
)
def get_validation_details(request: PatientRetrievalRequest):
    """
    Run the same source-to-report assembly and validation workflow as
    /generate-from-source, but return the validation details as JSON.
    """
    try:
        payload = _assemble_source_report_payload(request)
        return _collect_validation_details(payload)
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=502,
            detail=(
                "Database connection or report assembly failed. "
                "Check the source connection and read permissions."
            ),
        ) from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=500,
            detail="A required reference catalogue file is missing from the application.",
        ) from exc
    except Exception as exc:
        import logging
        logging.exception("Unexpected error during validation-details")
        raise HTTPException(
            status_code=500,
            detail=(
                "An internal error occurred while collecting validation details. "
                "Check the server terminal for the traceback."
            ),
        ) from exc
