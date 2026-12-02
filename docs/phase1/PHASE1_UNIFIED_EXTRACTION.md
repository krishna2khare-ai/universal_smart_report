# Phase 1 — Unified extraction adapter

## Where this document belongs

Keep this file at `docs/phase1/PHASE1_UNIFIED_EXTRACTION.md` in the project root. Keep the earlier audit at `docs/phase1/PHASE1_INGESTION_OCR_AUDIT.md` as well.

## What was added

- `app/services/unified_extraction/adapter.py`: read-only adapter that joins existing PyMuPDF and RapidOCR outputs page by page.
- `scripts/build_unified_extraction.py`: CLI entry point for an already ingested and processed document.
- `tests/phase1/test_unified_extraction_adapter.py`: isolated unit tests using temporary synthetic files.

The adapter does not upload files, run OCR, change the existing API routes, or rewrite the existing ingestion/OCR code. It reads `page_manifest.json`, the existing `extracted_text` files and OCR JSON/text files, then writes `unified_extraction.json` beside the manifest.

## Output location

`storage/processed/<document_id>/unified_extraction.json`

Each page includes its page number, page type, extraction method, text, line records, confidence, confidence status, extraction status and warnings. OCR bounding boxes and raw line confidence values are preserved.

## Run it

From the project root, after upload, page processing and OCR have completed:

```powershell
python scripts/build_unified_extraction.py YOUR_DOCUMENT_UUID
```

For a digital PDF, upload and process it; OCR is not needed for pages identified as `DIGITAL_TEXT`.

For scanned or mixed PDFs, run the existing OCR endpoint for that document before running the adapter. If OCR has not run, the adapter reports `OCR_NOT_RUN` rather than pretending extraction succeeded.

## Run tests

From the project root:

```powershell
python -m unittest discover -s tests/phase1 -v
```

These tests do not require a database, Groq API key, ChromaDB or the OCR model. They exercise only the adapter against synthetic page manifests and outputs.

## Status semantics

- `COMPLETED`: every manifest page has a successful extraction status.
- `PARTIAL`: at least one page has extracted text but one or more pages remain incomplete or require review.
- `INCOMPLETE`: no page has a successful extracted-text status.

`confidence_status=REVIEW_REQUIRED` is intentionally conservative. OCR confidence is not a clinical accuracy guarantee. No result, unit or reference interval should be interpreted as clinically verified solely because it was extracted.

## Important limitation

This phase unifies text and OCR line outputs; it does not extract structured laboratory observations or validate clinical values. Those are later phases. The adapter leaves the existing manifest and OCR artefacts unchanged.


## Coordinate-aware digital extraction (schema 1.1)

Digital PDF ingestion now retains three coordinate-aware representations in
`storage/processed/<document_id>/layout/page_NNN.json`:

- `words`: individual words with PDF-point bounding boxes and block/line/word IDs.
- `lines`: reconstructed lines with bounding boxes.
- `spans`: PyMuPDF text spans with font name, size, flags and bounding boxes.

The coordinate origin is the top-left of the PDF page and measurements are in
PDF points. The existing `extracted_text/page_NNN.txt` remains unchanged.

The unified extraction JSON adds:
- `layout`: the coordinate payload for digital pages (empty when not generated).
- `content_type`: `CLINICAL_RESULTS`, `HEADER_ONLY`, `ADMINISTRATIVE`,
  `TEXT_ONLY`, or `EMPTY`.

`page_type` continues to describe the ingestion/extraction source (for example,
`DIGITAL_TEXT` or `POTENTIALLY_SCANNED`). `content_type` describes what the page
contains. This avoids conflating digital text detection with clinical content.

Previously processed documents will not automatically have coordinate files.
Re-upload/reprocess a document using the updated ingestion code to generate
them. Reprocessing uses the existing ingestion pipeline and may rebuild that
document's processed output; preserve any output you need before doing so.

Coordinate extraction does not yet assign analyte/result/unit/reference-range
columns. That association is a later parsing step and must be validated against
the source page before clinical interpretation.
