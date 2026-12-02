# SPEC AMENDMENT 1: smart-report-v1 - owner decisions of 2026-12-01 (second request) + pinned contract

_Author: CEO. Date: 2026-12-01. Status: SPEC-READY. Read after `spec-smart-report-v1.md`; where they conflict, THIS file wins._

## A. Owner decisions (owner's words: "do it faster skip most checks"; "All the embeddings that are present in the
Chroma DB are approved and good to use. Do not care about the pending approval part of it")

1. **Knowledge review status (owner policy, overrides BR-SR-05, BR-SR-06, FR-RAG-05, FR-RAG-07, OQ-SR-01, OQ-SR-03).**
   Every chunk in the ChromaDB collection `medical_knowledge` is approved and usable, whatever its recorded
   `review_status` / `chunk_review_status_at_export`. Do not label explanations "pending review"; do not gate on review
   status. Still excluded: a chunk explicitly recorded REJECTED or SUPERSEDED (none exist today - keep the filter, it is free).
   The PostgreSQL status resolver (FR-RAG-05) is DEFERRED. Display the source citation (title + URL) as a normal source.
2. **Speed over ceremony.** No ADRs, options memos, MODULE.md files, QA screenshot bundles or per-merge audits. One audit at
   the end. Gates still run (they take about 10 s). Unchanged and NOT relaxed: the report banner (BR-SR-01: the words
   DRAFT, an em dash U+2014, PENDING CLINICIAN REVIEW), source-only patient data and reference ranges (BR-SR-02/03), no
   explanation without retrieved knowledge (BR-SR-07), no patient identifiers to the LLM (BR-SR-08), no writes to
   PostgreSQL/ChromaDB (BR-SR-09), no diagnosis/treatment (BR-SR-10), no value coercion (BR-SR-11).
3. **Synthetic corpus (new, FR-SYN).** Up to 20 synthetic lab reports similar to the real sample report S1 and to the other
   report layouts / lab tests already in the project, each with a ground-truth answer key, to test extraction and matching.

## B. New requirements - synthetic corpus
- FR-SYN-01: A seeded, reproducible generator (`scripts/synthetic/generate_synthetic_lab_reports.py`) writes 20 PDFs to
  `tests/fixtures/synthetic_lab_reports/`. At least 10 reproduce S1's layout (top-right QR-like block; bordered header box
  with Name / Age / Gender / PID No. / Ref By / Client Name / Registered, Sample Collected, Certified Date/Time; department
  title HEMATOLOGY / CLINICAL PATHOLOGY / BIOCHEMISTRY ...; bordered column header "Test Name - specimen & method | Result |
  Unit | Biological Ref. Interval"; profile heading and sub-headings; test names carrying "(method)" text that wraps to a
  second line; multi-page with the header repeated per page; urine/qualitative pages whose reference ranges are printed in a
  serif font about half a line BELOW the result row; "--End of Report --"; "Verified & Certified By" signature block;
  "Page X of Y"; an occasional trailing signature-only page). The rest follow the other layouts in the project (the
  `test_documents/smart_report_test_pack/` style) and cover the other test families seen there (biochemistry, lipid,
  liver, kidney, thyroid, serology, urine). At least 3 are scanned (page rasterized to an image, slight skew/noise, no text
  layer) and at least 1 is mixed (digital + scanned pages).
- FR-SYN-02: All identities and labs are fictional and visibly synthetic (patient names like "SYNTHETIC PATIENT 07", a small
  "SYNTHETIC TEST DOCUMENT - NOT FOR CLINICAL USE" footer line). No value, name or id from S1's patient.
- FR-SYN-03: One answer key per PDF (`<stem>.expected.json`) in the S1 oracle format (`storage/validation/expected/
  S1_58c919b7.expected.json` in the main checkout - read it for the shape): page counts, patient_metadata, and per observation
  page, section, test_name (as printed, wrapped lines joined by one space), value, unit (null when the Unit column is blank),
  reference_range, value_type (numeric / qualitative / range / text), specimen, panel_any_of, normalized_name_any_of,
  forbidden_loinc, kind (percent / absolute where relevant). Values are varied, with some out of range, plus qualitative
  (ABSENT, NIL, TRACE, POSITIVE, "2-3", colours), ranges with "<", ">", thousands separators, and units with the micro sign
  (U+00B5). Plus `manifest.json`.
- FR-SYN-04: A scorer (`scripts/synthetic/score_extraction.py`) compares pipeline output (`structured_observations.json` per
  the contract below, plus `document_metadata.json`) against an answer key and prints per-document and summary scores: count,
  name/value/unit/range exact match (after the oracle COMPARISON RULE), normalized-name hit, specimen, panel, forbidden-LOINC
  violations, metadata fields. Works on S1 (real key under storage/) and every synthetic key.

## C. Pinned contract (the CEO's decision; replaces the architect's waist for speed)
Producer: lane sr-extract. Consumers: sr-retrieval, the Wave 2 report lane, the scorer. Additive to today's
`structured_observations.json` - every existing key keeps its meaning.

Per observation (existing keys kept: `test_name`, `original_test_name`, `result`, `unit`, `reference_range`, `source_page`,
`extraction_method`, `confidence`, `source_bounding_boxes`, `candidate_loinc_codes`, `loinc_code`, `mapping_status`,
`review_status`, `source_line_numbers`), new keys:

| key | type | meaning |
|---|---|---|
| `normalized_test_name` | str or null | canonical name for retrieval, e.g. "Hemoglobin", "Urine pH" |
| `method` | str or null | method text split from the printed name |
| `value_type` | "NUMERIC" / "QUALITATIVE" / "RANGE" / "TEXT" | |
| `specimen` | "BLOOD" / "SERUM" / "PLASMA" / "URINE" / "STOOL" / "OTHER" / null | |
| `measurement_type` | str or null | e.g. "PERCENT", "ABSOLUTE_COUNT", "COUNT", "CONCENTRATION", "RATIO", "PHYSICAL", "QUALITATIVE" |
| `section_path` | list[str] | source headings top-down, e.g. ["HEMATOLOGY","CBC Haemogram Investigation","Leucocytes"] |
| `panel` | str | display panel, e.g. "Complete Blood Count", "Differential Count", "Platelet Indices", "Urinalysis" |
| `aliases` | list[str] | other names useful for retrieval |
| `mapping_status` | "MATCHED" / "AMBIGUOUS" / "UNMATCHED" | |
| `mapping_reason` | str | why |
| `range_comparison` | "NORMAL" / "HIGH" / "LOW" / "UNCLASSIFIED" | BR-SR-04 |

Top level of `structured_observations.json`: add `processing_warnings`: list of {"stage","message"}.
`document_metadata.json` patient block keys: `patient_name`, `patient_id`, `age`, `age_unit`, `sex`, `report_date`,
`registered_datetime`, `collected_datetime`, `reported_datetime`, `referred_by`, `laboratory_name` (null when not printed).
Explanation record (producer sr-retrieval, inside the report payload as today): add `explanation_status`
("EXPLAINED" / "EXPLANATION_UNAVAILABLE" / "SAFETY_BLOCKED") and per source `chunk_id`, `title`, `url`.
Paths: `app/core/paths.py` (owned by sr-extract) exposes `project_root()`, `storage_dir()`, `data_dir()`, `chroma_dir()`
honouring `SMART_REPORT_STORAGE_DIR`, `SMART_REPORT_DATA_DIR`, `CHROMA_DB_PATH`.

## D. Lane rules for real data and ChromaDB
- Never write into the main checkout's `storage/` or `data/`. For pipeline runs on real or sample PDFs, copy the input
  PDF(s) into a lane-private dir outside the project (e.g. `/tmp/sr-<lane>/storage/ingested/`) and set
  `SMART_REPORT_STORAGE_DIR` to it. The S1 answer key is read from the main checkout:
  `/Volumes/AMZ/universal_smart_report 2/storage/validation/expected/S1_58c919b7.expected.json`.
- ChromaDB in development: copy `/Volumes/AMZ/universal_smart_report 2/data/vector_db/chroma` to a lane-private dir and set
  `CHROMA_DB_PATH` to the copy. Never open the main checkout's store from a lane.
