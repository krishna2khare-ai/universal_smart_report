from fastapi import APIRouter, HTTPException
from functools import lru_cache
from pathlib import Path
import csv
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.schemas.source import DatabaseConnectionRequest
from app.connectors.connection_factory import create_database_engine
from app.services.schema_discovery.inspector import discover_database_schema
from app.services.schema_discovery.semantic_profiler import profile_database_schema
from app.services.catalogue_adapters.sqlserver_catalogue_adapter import (
    load_catalogue_records,
)
from app.services.relationship_validation.hierarchy_analyzer import (
    analyze_catalogue_hierarchy,
)

from app.schemas.patient_retrieval import PatientRetrievalRequest
from app.services.patient_retrieval.retriever import retrieve_patient_data
from app.services.patient_retrieval.result_hierarchy_integrator import (
    build_report_payload,
)
from app.services.catalogue_adapters.catalogue_gap_analyzer import (
    diagnose_catalogue_gaps,
)

from app.services.result_validation.validator import (
    validate_report_hierarchy
)

@lru_cache(maxsize=1)
def load_ucum_unit_codes() -> frozenset[str]:
    """Load atomic UCUM unit/base-unit codes once per API process."""
    project_root = Path(__file__).resolve().parents[2]
    catalogue_path = project_root / "data" / "processed" / "unit_catalogue.csv"
    if not catalogue_path.is_file():
        raise FileNotFoundError(f"UCUM unit catalogue not found: {catalogue_path}")

    codes: set[str] = set()
    with catalogue_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        required = {"entry_type", "code"}
        if not required.issubset(set(reader.fieldnames or [])):
            raise ValueError("UCUM catalogue must contain entry_type and code columns")
        for row in reader:
            entry_type = (row.get("entry_type") or "").strip().casefold()
            code = (row.get("code") or "").strip()
            if entry_type in {"unit", "base-unit"} and code:
                codes.add(code)
    if not codes:
        raise ValueError("UCUM unit catalogue contains no unit codes")
    return frozenset(codes)


router = APIRouter(prefix="/api/v1/sources", tags=["Catalogue"])


@router.post("/catalogue-hierarchy")
def inspect_catalogue_hierarchy(request: DatabaseConnectionRequest):
    """
    Discover a source catalogue, adapt its hierarchy metadata, and return
    a source-neutral hierarchy report.

    This endpoint reads catalogue metadata only. It does not retrieve patient
    records or modify the source database. If catalogue selection is ambiguous,
    hierarchy analysis is skipped and candidate diagnostics are returned.
    """
    engine = None

    try:
        if request.engine != "mssql":
            raise HTTPException(
                status_code=400,
                detail=(
                    "The current catalogue adapter is configured for the "
                    "validated SQL Server source only."
                ),
            )

        engine = create_database_engine(request)

        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))

        schema_report = discover_database_schema(
            engine=engine,
            schema_name=request.schema_name,
        )
        profiling_report = profile_database_schema(schema_report)

        catalogue_report = load_catalogue_records(
            engine=engine,
            profiling_report=profiling_report,
        )

        # Do not pass an empty catalogue into the hierarchy analyzer.
        # An empty input can otherwise produce a misleading COMPLETED status.
        if catalogue_report.get("status") == "REVIEW_REQUIRED" or not catalogue_report.get("records"):
            return {
                "success": True,
                "message": (
                    "Catalogue discovery requires review. Hierarchy analysis "
                    "was not run."
                ),
                "catalogue_report": {
                    "status": catalogue_report.get("status", "REVIEW_REQUIRED"),
                    "catalogue_object": catalogue_report.get("catalogue_object"),
                    "summary": catalogue_report.get("summary", {}),
                    "review_required": catalogue_report.get("review_required", []),
                    "catalogue_candidates": catalogue_report.get(
                        "catalogue_candidates", []
                    ),
                    "notice": catalogue_report.get("notice"),
                },
                "hierarchy_report": {
                    "status": "NOT_RUN",
                    "reason": "CATALOGUE_SELECTION_REQUIRES_REVIEW",
                    "summary": {
                        "catalogue_records_received": 0,
                        "profiles": 0,
                        "tests": 0,
                        "subtests": 0,
                        "standalone_tests": 0,
                        "results_attached": 0,
                        "results_unmatched": 0,
                        "review_items": 0,
                    },
                    "notice": (
                        "Hierarchy analysis is intentionally skipped until "
                        "a catalogue object is selected and reviewed."
                    ),
                },
            }

        hierarchy_report = analyze_catalogue_hierarchy(
            catalogue_records=catalogue_report["records"],
            results=[],
        )

        return {
            "success": True,
            "message": "Catalogue hierarchy analysis completed.",
            "catalogue_report": {
                "status": catalogue_report.get("status", "COMPLETED"),
                "catalogue_object": catalogue_report.get("catalogue_object"),
                "summary": catalogue_report.get("summary", {}),
                "review_required": catalogue_report.get("review_required", []),
                "catalogue_candidates": catalogue_report.get(
                    "catalogue_candidates", []
                ),
                "notice": catalogue_report.get("notice"),
            },
            "hierarchy_report": hierarchy_report,
        }

    except HTTPException:
        raise

    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    except SQLAlchemyError:
        raise HTTPException(
            status_code=502,
            detail=(
                "Database connection or catalogue query failed. "
                "Check the connection and read permissions."
            ),
        )

    except Exception:
        raise HTTPException(
            status_code=500,
            detail="An internal error occurred during catalogue hierarchy analysis.",
        )

    finally:
        if engine is not None:
            engine.dispose()


@router.post("/report-data")
def build_patient_report_data(request: PatientRetrievalRequest):
    """
    Build a draft report payload from the selected patient's source results
    and the validated source catalogue hierarchy.

    This endpoint is admin-operated. It reads source data only and does not
    write to the source database or approve/release a clinical report.
    """
    engine = None

    try:
        if request.connection.engine != "mssql":
            raise HTTPException(
                status_code=400,
                detail=(
                    "The current catalogue hierarchy adapter is validated "
                    "for the SQL Server source only."
                ),
            )

        engine = create_database_engine(request.connection)

        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))

        # Discover and profile schema once for both catalogue and results.
        schema_report = discover_database_schema(
            engine=engine,
            schema_name=request.connection.schema_name,
        )
        profiling_report = profile_database_schema(schema_report)

        catalogue_report = load_catalogue_records(
            engine=engine,
            profiling_report=profiling_report,
        )

        if (
            catalogue_report.get("status") == "REVIEW_REQUIRED"
            or not catalogue_report.get("records")
        ):
            raise HTTPException(
                status_code=409,
                detail={
                    "message": "Catalogue selection requires review.",
                    "catalogue_status": catalogue_report.get("status"),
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

        catalogue_gap_report = diagnose_catalogue_gaps(
            engine=engine,
            profiling_report=profiling_report,
            catalogue_report=catalogue_report,
            retrieval_report=retrieval_report,
        )

        # Keep only explicitly identified patient fields for the report
        # envelope. The original retrieval response remains available to
        # the admin caller if needed, but raw source rows are not duplicated.
        patient = retrieval_report.get("patient") or {}
        semantic = patient.get("semantic_values")
        semantic = semantic if isinstance(semantic, dict) else {}

        patient_metadata = {
            key: semantic.get(key)
            for key in ("patient_name", "age", "sex")
            if semantic.get(key) is not None
        }

        report_payload = build_report_payload(
            hierarchy_report=hierarchy_report,
            retrieval_report=retrieval_report,
            patient_metadata=patient_metadata,
        )
        
        known_unit_codes = load_ucum_unit_codes()
        report_payload["hierarchy"] = validate_report_hierarchy(
            report_payload["hierarchy"],
            patient_metadata=report_payload.get("patient_metadata", {}),
            known_unit_codes=known_unit_codes,
        )

        report_payload["result_validation"] = (
            report_payload["hierarchy"].get("result_validation", {})
        )

        return {
            "success": True,
            "message": "Draft report data assembled successfully.",
            "catalogue": {
                "object": catalogue_report.get("catalogue_object"),
                "summary": catalogue_report.get("summary", {}),
            },
            "retrieval": {
                "result_count": retrieval_report.get("result_count", 0),
                "result_limit": retrieval_report.get("result_limit"),
                "results_truncated_possible": retrieval_report.get(
                    "results_truncated_possible", False
                ),
                "source_mapping": retrieval_report.get("source_mapping", {}),
            },
            "catalogue_gap_diagnostics": catalogue_gap_report,
            "report_payload": report_payload,
        }

    except HTTPException:
        raise

    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    except SQLAlchemyError:
        raise HTTPException(
            status_code=502,
            detail=(
                "Database connection or report-data assembly failed. "
                "Check the source connection and read permissions."
            ),
        )

    except Exception:
        import logging
        logging.exception("Unexpected error during /report-data assembly")
        raise HTTPException(
            status_code=500,
            detail="An internal error occurred during report-data assembly. Check the server terminal for the traceback.",
        )

    finally:
        if engine is not None:
            engine.dispose()
