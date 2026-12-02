
from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from app.services.ingestion.page_processor import process_document
from app.services.ingestion.document_ingestion import ingest_document
from app.services.ingestion.ocr_router import process_ocr_document

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.schemas.source import DatabaseConnectionRequest
from app.connectors.connection_factory import create_database_engine
from app.services.schema_discovery.inspector import discover_database_schema

from app.services.schema_discovery.semantic_profiler import (
    profile_database_schema,
)

from app.services.schema_discovery.semantic_profiler import (
    profile_database_schema,
)

from app.services.relationship_validation.validator import (
    validate_database_relationships,
)

from app.schemas.patient_retrieval import PatientRetrievalRequest

from app.services.patient_retrieval.retriever import (
    retrieve_patient_data,
)

from app.api.catalogue import router as catalogue_router

from app.api.reports import router as reports_router

from app.api.admin import router as admin_router
from app.api.knowledge import router as knowledge_router

# =========================================================
# FASTAPI APPLICATION
# =========================================================


app = FastAPI(
    title="Universal Smart Report Generator",
    description=(
        "API for uploading, validating and processing "
        "laboratory reports."
    ),
    version="1.0.0",
)

app.include_router(catalogue_router)
app.include_router(reports_router)
app.include_router(admin_router)
app.include_router(knowledge_router)
# =========================================================
# CORS CONFIGURATION
# =========================================================

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Restrict this before production.
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# =========================================================
# ROOT ENDPOINT
# =========================================================

@app.get("/")
def root():

    return {
        "project": "Universal Smart Report Generator",
        "status": "running",
        "phase": 2,
        "module": "Document Ingestion",
    }


# =========================================================
# HEALTH CHECK
# =========================================================

@app.get("/health")
def health_check():

    return {
        "status": "healthy",
        "service": "document-ingestion",
    }


# =========================================================
# DOCUMENT UPLOAD ENDPOINT
# =========================================================

@app.post("/api/v1/documents/upload")
async def upload_document(
    file: UploadFile = File(...)
):

    try:

        metadata = await ingest_document(file)

        return {
            "success": True,
            "message": "Document uploaded and validated successfully.",
            "document": metadata,
        }

    except ValueError as exc:

        raise HTTPException(
            status_code=400,
            detail=str(exc),
        )

    except Exception as exc:

        print(f"Document ingestion error: {exc}")

        raise HTTPException(
            status_code=500,
            detail="An internal error occurred during document ingestion.",
        )

# =========================================================
# DOCUMENT PAGE PROCESSING ENDPOINT
# =========================================================

@app.post("/api/v1/documents/{document_id}/process")
def process_uploaded_document(document_id: str):

    try:

        result = process_document(document_id)

        return {
            "success": True,
            "message": "Document pages processed successfully.",
            "result": result,
        }

    except FileNotFoundError as exc:

        raise HTTPException(
            status_code=404,
            detail=str(exc),
        )

    except ValueError as exc:

        raise HTTPException(
            status_code=400,
            detail=str(exc),
        )

    except Exception as exc:

        print(f"Page processing error: {exc}")

        raise HTTPException(
            status_code=500,
            detail="An internal error occurred during page processing.",
        )

# =========================================================
# OCR PROCESSING ENDPOINT
# =========================================================

@app.post("/api/v1/documents/{document_id}/ocr")
def run_document_ocr(document_id: str):

    try:

        result = process_ocr_document(document_id)

        return {
            "success": result["failed_pages"] == 0,
            "message": "OCR processing finished.",
            "result": result,
        }

    except FileNotFoundError as exc:

        raise HTTPException(
            status_code=404,
            detail=str(exc),
        )

    except ValueError as exc:

        raise HTTPException(
            status_code=400,
            detail=str(exc),
        )

    except Exception as exc:

        print(f"OCR processing error: {exc}")

        raise HTTPException(
            status_code=500,
            detail="An internal error occurred during OCR processing.",
        )

# =========================================================
# UNIVERSAL DATABASE SCHEMA DISCOVERY
# =========================================================

@app.post("/api/v1/sources/discover")
def discover_source_schema(
    request: DatabaseConnectionRequest
):

    engine = None

    try:

        # Create database connection dynamically.
        engine = create_database_engine(request)

        # Verify connectivity.
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))

        # Discover database metadata.
        schema_report = discover_database_schema(
            engine=engine,
            schema_name=request.schema_name,
        )

        return {
            "success": True,
            "message": "Database schema discovered successfully.",
            "schema_report": schema_report,
        }

    except ValueError as exc:

        raise HTTPException(
            status_code=400,
            detail=str(exc),
        )

    except SQLAlchemyError:

        # Do not expose connection strings or credentials.
        raise HTTPException(
            status_code=502,
            detail=(
                "Database connection or schema inspection failed. "
                "Check the database configuration and permissions."
            ),
        )

    except Exception:

        raise HTTPException(
            status_code=500,
            detail="An internal error occurred during schema discovery.",
        )

    finally:

        if engine is not None:
            engine.dispose()

@app.post("/api/v1/sources/profile")
def profile_source_schema(request: DatabaseConnectionRequest):
    engine = None

    try:
        engine = create_database_engine(request)

        # First discover the source database structure.
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))

        schema_report = discover_database_schema(
            engine=engine,
            schema_name=request.schema_name,
        )

        # Then identify candidate semantic roles.
        profiling_report = profile_database_schema(schema_report)

        return {
            "success": True,
            "message": "Database schema profiling completed.",
            "profiling_report": profiling_report,
        }

    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    except SQLAlchemyError:
        raise HTTPException(
            status_code=502,
            detail=(
                "Database connection or schema inspection failed. "
                "Check the connection and database permissions."
            ),
        )

    except Exception:
        raise HTTPException(
            status_code=500,
            detail="An internal error occurred during schema profiling.",
        )

    finally:
        if engine is not None:
            engine.dispose()

@app.post("/api/v1/sources/validate-relationships")
def validate_source_relationships(request: DatabaseConnectionRequest):
    engine = None

    try:
        engine = create_database_engine(request)

        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))

        schema_report = discover_database_schema(
            engine=engine,
            schema_name=request.schema_name,
        )

        profiling_report = profile_database_schema(schema_report)

        validation_report = validate_database_relationships(
            engine=engine,
            profiling_report=profiling_report,
            max_candidates=60,
        )

        return {
            "success": True,
            "message": "Database relationship validation completed.",
            "database": {
                "engine": request.engine,
                "database": request.database,
                "schema": request.schema_name,
            },
            "validation_report": validation_report,
        }

    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    except SQLAlchemyError:
        raise HTTPException(
            status_code=502,
            detail=(
                "Database connection or relationship validation failed. "
                "Check the connection and read permissions."
            ),
        )

    except Exception:
        raise HTTPException(
            status_code=500,
            detail="An internal error occurred during relationship validation.",
        )

    finally:
        if engine is not None:
            engine.dispose()

# =========================================================
# PHASE 5 – UNIVERSAL PATIENT DATA RETRIEVAL
# =========================================================

@app.post("/api/v1/patients/retrieve")
def retrieve_patient(request: PatientRetrievalRequest):
    engine = None

    try:
        # Create a connection to the selected source database.
        engine = create_database_engine(request.connection)

        # Verify the database connection.
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))

        # Discover the source database schema dynamically.
        schema_report = discover_database_schema(
            engine=engine,
            schema_name=request.connection.schema_name,
        )

        # Identify semantic roles of tables and columns.
        profiling_report = profile_database_schema(schema_report)

        # Retrieve the patient and associated laboratory results.
        retrieval_report = retrieve_patient_data(
            engine=engine,
            profiling_report=profiling_report,
            patient_identifier=request.patient_identifier,
            max_records=request.max_records,
        )

        return {
            "success": True,
            "message": "Patient data retrieval completed.",
            "data": retrieval_report,
        }

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        )

    except SQLAlchemyError:
        raise HTTPException(
            status_code=502,
            detail=(
                "Database retrieval failed. "
                "Check the database connection and read permissions."
            ),
        )

    except Exception:
        raise HTTPException(
            status_code=500,
            detail="An internal error occurred during patient retrieval.",
        )

    finally:
        if engine is not None:
            engine.dispose()
