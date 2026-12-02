# Universal Smart Report Generator — Synthetic PDF Test Pack

## Important
All documents in this pack are synthetic, generated for software testing. They do not contain patient records from the supplied mTatva archive and must not be used for clinical decisions.

## Folder structure
- `training/`: examples for developing extraction rules and parsing logic.
- `validation/`: holdout examples for checking changes during development.
- `test/`: final smoke-test examples, including a two-page mixed digital/scanned PDF.
- Each split contains `ground_truth.json` with expected page type, extraction method, content category, and source observations.

## Recommended use
1. Extract the `training`, `validation`, and `test` folders into your existing project's `test_documents/synthetic_pack/` directory.
2. Upload the PDFs through the existing document upload endpoint.
3. Run the existing page-processing/OCR endpoints as required.
4. Build unified extraction using `python -m scripts.build_unified_extraction <document_id>`.
5. Compare the output with the matching `ground_truth.json`.

## Mixed PDF
`test/TST_003_mixed_digital_scanned.pdf` contains:
- Page 1: digitally generated text (expected PyMuPDF).
- Page 2: rasterised scanned image (expected RapidOCR).

## Training data note
This is a small synthetic QA corpus, not a model-training dataset. Do not train a clinical model or LLM from these few PDFs. Use it to test ingestion, OCR, extraction, schema consistency, and validation logic. For actual model training, use a properly licensed, de-identified, clinically curated dataset with expert-reviewed labels and an appropriate governance process.
