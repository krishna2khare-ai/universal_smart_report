# Phase 1 — Existing PDF ingestion and OCR audit

**Project:** Universal Smart Report Generator  
**Reviewed archive:** `universal_smart_report_cleaned.zip`  
**Scope:** Static review of document ingestion, page processing, OCR routing, API wiring, existing result validation, and included sample manifests/text outputs.

## 1. Existing pipeline

1. `POST /api/v1/documents/upload` calls `ingest_document()`.
2. `document_ingestion.py` checks extension, streams the upload to disk in 1 MiB chunks, enforces a 25 MiB limit, validates the file signature, inspects PDF pages or validates an image, calculates SHA-256, and writes metadata JSON.
3. `POST /api/v1/documents/{document_id}/process` calls `process_document()`.
4. `page_processor.py` extracts text with PyMuPDF for pages containing at least 30 non-whitespace characters. Other PDF pages are rendered to PNG at 200 DPI. Uploaded images are normalised to RGB PNG.
5. `POST /api/v1/documents/{document_id}/ocr` calls `process_ocr_document()`.
6. `ocr_router.py` runs RapidOCR on pages marked `ocr_required`, writes per-page text and JSON with bounding boxes and confidence values, and writes `ocr_summary.json`.

The pipeline is currently a sequence of three separate API calls. It does not yet provide a single end-to-end “upload → extract all pages → structured lab observations” operation.

## 2. Existing output formats

### Ingestion metadata JSON

Includes document UUID, original/stored filename, extension, byte size, SHA-256, document classification, ingestion status/time, absolute storage path, and page inspection details.

### Page manifest JSON

Includes document UUID, original filename, original document type, processing status/time, page count, count of digital-text pages, count of pages requiring OCR, render DPI, and per-page records. A page record includes page number/type, dimensions, character count, text/image file paths, OCR-required flag, and processing status.

### Digital page output

`storage/processed/<document_id>/extracted_text/page_NNN.txt`

Contains PyMuPDF-extracted text for each page classified as digital.

### OCR output

`storage/processed/<document_id>/ocr/text/page_NNN.txt`

`storage/processed/<document_id>/ocr/json/page_NNN.json`

Each OCR line includes recognised text, confidence, confidence status, and bounding box. A document-level `ocr_summary.json` records totals and page-level outcomes.

## 3. Findings — issues to address before the new agent

| Priority | Finding | Impact | Recommendation |
|---|---|---|---|
| High | OCR dependencies are not declared in the main `requirements.txt`. `rapidocr_onnxruntime` is imported at module load; Pillow is also used. | A clean install can fail while importing the FastAPI application. | Create one consolidated, pinned requirements file after confirming the local Python version and installed package versions. Include PyMuPDF, Pillow and RapidOCR runtime. |
| High | Digital-page text and OCR-page text are written to different directories and there is no unified page-text result. | Downstream extraction has to branch by page type and can accidentally omit one class of page. | Add a normalised `pages[]` extraction contract that returns text, page number, source (`pymupdf`/`rapidocr`), confidence and bounding boxes. |
| High | Upload, page processing and OCR are separate endpoints. | Clients must coordinate three calls and track state. Partial completion is not represented as one workflow. | Keep existing endpoints stable; build a new orchestrator endpoint that calls the existing stages and reports each stage's status. |
| High | Re-running `process_document()` deletes the existing processed directory before rebuilding it. | Existing OCR outputs and review artefacts for that document can be deleted on a retry. | Use run-specific output directories or archive the previous run; never delete reviewed outputs automatically. |
| Medium | The 30-character page threshold is a heuristic. | A sparse digital page can be sent to OCR; a scanned page with an embedded text layer may be classified as digital even if its text is poor. | Keep this as initial routing only; add page-level text quality checks and a fallback-to-OCR option. |
| Medium | OCR confidence threshold is fixed at 0.50. | Confidence is not calibrated to the correctness of medical names, values, decimals or units. | Preserve raw confidence; separately flag clinically important tokens and uncertain numeric/unit pairs for review. Do not treat 0.50 as a clinical accuracy guarantee. |
| Medium | OCR failures are caught and stored as raw exception strings. | Error text can include machine paths and implementation details. | Store stable error codes and sanitised messages; keep detailed exceptions in protected server logs. |
| Medium | Page manifest stores absolute Windows paths. | Moving the project to another machine or operating system can break path resolution and makes artefacts non-portable. | Store project-relative paths and resolve them against the configured storage root at runtime. |
| Medium | Image normalisation converts to RGB but does not explicitly apply EXIF orientation. | Some mobile photos may appear rotated during OCR. | Apply EXIF transpose before conversion and rendering. |
| Medium | The OCR engine is instantiated at module import. | Import/startup can be slow and startup fails if the optional OCR runtime is missing. | Lazy-load the engine on first OCR request or manage it through FastAPI lifespan/startup with a clear health status. |
| Low | `main.py` repeats the `profile_database_schema` import. | Minor code duplication. | Remove duplicate import during a later cleanup pass. |
| Low | CORS currently allows all origins, methods and headers with credentials. | Too permissive for a deployed service. | Restrict origins and methods before deployment; not required to change for local Phase 1 evaluation. |

## 4. Existing validation module

`app/services/result_validation/validator.py` validates already-structured records with `source_values` and `semantic_values`. It handles missing/numeric/qualitative results, unit presence, UCUM validation, reference-range parsing, and source range variants. This is useful downstream, but it is **not a PDF table extractor** and should not be fed raw page text directly.

The validator's stated design preserves source values and does not diagnose or select demographic ranges without explicit evidence. That behaviour should be retained.

## 5. Sample artefacts found in the archive

The project contains examples of:

- A four-page digital PDF, with PyMuPDF text saved for all four pages. It contains multiple panels in one document (CBC/haematology and urine routine analysis), demonstrating why report classification must support multi-panel reports.
- A two-page scanned PDF, with both pages rendered to PNG and marked for OCR.
- A single image upload, normalised to PNG and marked for OCR.

This confirms that both digital and scanned routes have been exercised at least once in the project. The archive does not include enough OCR JSON examples to establish actual OCR accuracy or validate numeric extraction quality.

## 6. Phase 1 decision

**Reuse:** upload validation, SHA-256, PyMuPDF page inspection, page rendering, RapidOCR line output, and current structured-result validation.

**Do not rewrite yet:** the existing ingestion modules or result validator.

**Build next:** a read-only adapter that consumes the existing manifest plus digital/OCR page outputs and emits a unified page-text JSON. This is the safest first implementation step for the new PDF-based agent.

## 7. Phase 1 acceptance checks

- [ ] One digital PDF produces text for every page.
- [ ] One scanned PDF produces OCR text and line-level confidence for every page.
- [ ] One mixed PDF routes each page independently.
- [ ] One image upload produces an OCR-ready page.
- [ ] Reprocessing does not destroy a prior reviewed run.
- [ ] Output paths remain valid after moving the project folder.
- [ ] Every extracted line retains its source page and extraction method.
- [ ] Low-confidence numeric values/units are flagged for review, not silently accepted.
- [ ] Existing upload/process/OCR API contracts continue to work.

## 8. Verification limits

This was a static archive review. Python AST parsing succeeded for all 118 Python files in the cleaned archive (using UTF-8 with BOM support). The application was not launched, database connections were not tested, and pytest was not run because this environment does not reproduce the user's local dependency/database configuration. The archive's sample outputs were inspected, but no fresh OCR benchmark was performed.
