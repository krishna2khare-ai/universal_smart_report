# SPEC: smart-report-v1 - original lab PDF to accurate draft Smart Report

_Type: program. Author: CEO, from the owner's request. Date: 2026-12-01._
_Status: SPEC-READY._

Read `company/specs/owner-request-2026-12-01.md` FIRST and in full. It is the owner's own text and it
is the requirement. This spec gives it stable IDs, binary acceptance, decided fallbacks and build
readiness. Where this file and the owner's text seem to disagree, the owner's text wins and the
disagreement is a doc-CR.

## Part 1 - Product requirements

### Problem
See owner's request, sections 1-3.

### Goal and success metrics
Every original sample lab report in the project is converted by the existing generate-from-file
pipeline into a draft Smart Report PDF whose patient data, results, units and reference ranges
match the source exactly, whose explanations are grounded only in permitted retrieved knowledge,
and whose gaps are stated rather than hidden. Success = the owner's acceptance checklist (request
section 6) items 1-10 true on macOS with evidence; item 11 (Windows) is an owner step.

### Sample corpus (facts from the 2026-12-01 inventory - real data, gitignored, main checkout only)
| Key | Source file(s) under `storage/ingested/` | What it is | Expected handling |
|---|---|---|---|
| S1 | `58c919b7-...pdf` (same bytes as `41a5daff`, `d69d4dd7`, `test_documents/58c919b7-...pdf`) | 4-page digital report: CBC p1 (19 rows), platelets p2 (5), urinalysis p3 (16), certification p4 | Convert; 40/40 observations |
| S2 | `c84c48d4-...pdf` (same bytes as `b4b98144`, `test_documents/c84c48d4-...pdf`) | 2-page scanned report (no text layer) | Convert via OCR path; record accuracy honestly |
| R1 | `4a9935b4-...pdf` | A previously generated Smart Report (ReportLab, 5 pages) | Reject (FR-EXT-07) |
| R2 | `1e675696-...png` | Image, not a PDF | Reject (FR-EXT-07, OQ-SR-05) |
| T* | `test_documents/smart_report_test_pack/{training,validation,test}/*.pdf` (9 synthetic; `009ae7ed`, `12ead9e5`, `d099961d` are uploads of TST_003, TST_002, TST_001) | Synthetic digital / scanned / mixed with `ground_truth.json` | Convert all; regression-test against ground truth |

### Users and personas
- Owner/developer (runs the pipeline locally on macOS now, Windows later).
- Clinician reviewer (reads the draft; nothing is released without them - out of this program's tooling).
- Patient (end reader of a reviewed report; never sees an unreviewed draft through this system).

### User stories and acceptance criteria
- US-SR-1: As the owner, I upload an original lab PDF to `POST /api/v1/reports/generate-from-file` (or run
  `scripts/generate_smart_report.py <pdf>`) and receive a draft Smart Report PDF.
  - AC: given S1, when generated, then the PDF exists, every page shows the BR-SR-01 banner, the overview says
    40 observations, and each of the 40 rows shows the source name, value, unit and range verbatim.
- US-SR-2: As the owner, I can see for every observation whether an explanation exists, from which source, and
  with which knowledge review status.
  - AC: given an observation with no permitted relevant knowledge, its row says explanation unavailable /
    clinician review required, and no LLM call was made for it (asserted with a stubbed LLM).
- US-SR-3: As the owner, I get a coverage and consistency picture I can act on without anyone touching the DBs.
  - AC: the consistency report states Chroma counts/status breakdown/duplicates now, and the PostgreSQL side either
    with real numbers or as "NOT VERIFIED - PostgreSQL unreachable" (never fabricated).

### Functional requirements

**ENV - Phase 0, macOS environment and portability**
- FR-ENV-01: Pinned, cross-platform dependencies (`requirements.txt`, legacy SQL drivers split out). DONE at adoption (CR-0001); docs in FR-WIN-01.
- FR-ENV-02: One project-paths module resolves project root, storage dir, data dir and Chroma dir from the project root
  (never the cwd), with env overrides `SMART_REPORT_STORAGE_DIR`, `SMART_REPORT_DATA_DIR`, `CHROMA_DB_PATH`. Every active-
  pipeline module and every test that touches `storage/` or `data/` uses it. AC: test runs resolution from a different
  cwd and gets the same paths; grep finds no `Path("storage")`, `C:\`, `/Users/`, or `Path.cwd()` path building in `app/`.
- FR-ENV-03: Opening ChromaDB on any read path never creates or modifies anything: uses `get_collection` (not
  `get_or_create_collection`), no `collection.modify`, no `mkdir`. A missing store or collection raises a clear error naming the
  resolved path. AC: test against an empty temp dir raises and leaves the dir untouched; chroma-integrity gate stays green
  after a full sample run.
- FR-ENV-04: `env.example` (committed, no leading dot - see DECISIONS) lists every env var the active workflow reads, names and
  comments only, no values.
- FR-ENV-05: Baseline suite result recorded before modifications. DONE: 71 passed + 21 subtests (RESUME).

**EXT - Phase 1, PDF extraction**
- FR-EXT-01: `app/services/observation_extraction/parser.py` performs coordinate-aware table extraction using word
  coordinates (`layout/page_NNN.json` or PyMuPDF words), with headers and column boundaries detected per table, reusing the
  working logic of `scripts/reextract_coordinate_observations.py`. The parser becomes the single writer of
  `structured_observations.json`; the script becomes a thin caller of the parser.
- FR-EXT-02: Each observation carries: original test name, value as printed (string), unit, reference range as printed,
  method (when printed), section/profile heading, source page number, value type (numeric / qualitative / range / text).
- FR-EXT-03: Qualitative and range values are preserved verbatim (ABSENT, NIL, NEGATIVE, TRACE, "2-3", colours,
  appearances); none is converted to a number.
- FR-EXT-04: Wrapped test names, repeated page headers, multi-page tables and section headings are handled.
- FR-EXT-05: Administrative text, signatures, certification pages, footers and page headers never become observations.
- FR-EXT-06: Patient metadata extracted only from the PDF: patient name, patient ID, age and age unit, sex, report date,
  laboratory details. A field not found is null - never inferred or invented.
- FR-EXT-07: generate-from-file rejects, with a 4xx and a human reason and without producing a report: non-PDF input
  (image), unreadable/encrypted PDF, a PDF that is a previously generated Smart Report, and a PDF yielding zero laboratory
  observations.
- FR-EXT-08: S1 yields exactly 40 observations (19/5/16 by page, 0 from page 4), each value, unit and range identical to
  the source PDF, checked by an acceptance test against a hand-verified expected file (OQ-SR-04).
- FR-EXT-09: The existing OCR path (not rewritten) is run on the scanned and mixed synthetic documents and on S2, and the
  per-document field accuracy against ground truth is recorded; defects found are fixed only inside the extraction lane.
- FR-EXT-10: No extraction stage swallows an error: failures and dropped rows are recorded in the payload
  (`processing_warnings`) and logged.

**NORM - Phase 2, normalization, LOINC, panels**
- FR-NORM-01: The original test name is kept for display; a separate normalized name is produced for retrieval.
- FR-NORM-02: Method descriptions are split out of the test name into `method` without losing them.
- FR-NORM-03: Indian/British terms, abbreviations and aliases resolve (Haemoglobin -> Hemoglobin, PCV -> Hematocrit,
  Leucocytes -> White blood cells, Pus cells -> urinary WBC in urine context, Bile pigments -> urine bilirubin,
  Reaction -> urine pH, and the rest of S1 and the synthetic pack), driven by
  `app/services/observation_extraction/loinc_mapping_config.json` and the existing catalogue.
- FR-NORM-04: Specimen, panel, measurement type and unit disambiguate. Never conflated: blood RBC vs urine RBC, blood
  leukocytes vs urine pus cells, urine vs serum protein, plateletcrit vs procalcitonin, differential % vs absolute count.
- FR-NORM-05: A LOINC code is attached only when name, specimen and property/unit agree; otherwise none, with a match status
  (MATCHED / AMBIGUOUS / UNMATCHED) and reason. Attached codes stay candidates (`PENDING_REVIEW`).
- FR-NORM-06: Observations are grouped into the report's actual sections/panels (e.g. Complete Blood Count, Differential
  Count, Platelet Indices, Urinalysis physical / chemical / microscopic), source headings first, catalogue membership second.
- FR-NORM-07: Unmatched observations are preserved, grouped and displayed - never dropped.
- FR-NORM-08: For S1, all 40 observations have a correct normalized name, specimen and panel per a hand-verified expected
  table, with zero FR-NORM-04 conflations.

**RAG - Phase 3, knowledge retrieval and safety metadata**
- FR-RAG-01: The improved retrieval is the one generate-from-file actually calls (`rag_report_integration.py` ->
  `retriever_hybrid.search_knowledge`), and `scripts/evaluate_rag_retrieval.py` evaluates that same function. The unused
  `rag_pipeline*.py` modules are not the target.
- FR-RAG-02: Retrieval input includes normalized name, original name, validated LOINC (if any), specimen, panel and
  measurement type.
- FR-RAG-03: Retrieval is hybrid (semantic + keyword) plus deterministic test-to-knowledge links where available (OQ-SR-02).
- FR-RAG-04: Each candidate chunk passes a relevance check (about this test, specimen-consistent) before reaching the LLM;
  similarity score alone never admits a chunk. Rejections are recorded with a reason.
- FR-RAG-05: Review status per chunk is resolved from PostgreSQL by chunk id when reachable; otherwise from Chroma metadata
  reading BOTH legacy (`review_status`, `source_review_status`) and export keys (`chunk_review_status_at_export`,
  `source_review_status_at_export`, `*_content_use_allowed_at_export`), marked unverified (OQ-SR-01).
- FR-RAG-06: REJECTED, SUPERSEDED, NEEDS_CHANGES, unknown-status and not-permitted-content chunks are never used.
- FR-RAG-07: Pending-review knowledge is used only as labelled draft-only knowledge, never shown as approved (OQ-SR-03).
- FR-RAG-08: With no relevant permitted knowledge, no LLM call is made; the observation is kept with explanation status
  EXPLANATION_UNAVAILABLE and clinician review required.
- FR-RAG-09: The LLM answers only from the supplied chunks; output whose citations do not map to supplied chunks, or with
  none, is discarded and the observation falls back to FR-RAG-08.
- FR-RAG-10: The medical safety rules (no diagnosis, no treatment advice, no invented emergency guidance) run on the
  production path over LLM output; the duplicated rule sets in `rag_pipeline*.py` are consolidated into one module used by
  the production path and by the existing safety tests.

**SYNC - Phase 4, PostgreSQL and ChromaDB consistency (read-only in this program)**
- FR-SYNC-01: A read-only consistency report script produces JSON + Markdown: Chroma count, metadata schema variants,
  review-status breakdown, duplicates (by `content_hash` and text), embedding model/dimension, ids; and, when PostgreSQL is
  reachable, chunk counts, chunks missing from Chroma (by status), approved-but-missing, duplicates, and link-table counts.
  Unreachable PostgreSQL is reported as such.
- FR-SYNC-02: A sync procedure exists with dry-run as the default and only mode exercised in this program: missing-chunk and
  duplicate detection, review-status / licensing filters, embedding-model compatibility check, metadata normalization plan,
  error report, post-sync validation plan. An apply mode refuses to run without an explicit owner-authorization flag AND a
  verified backup path, and is never run in this program.
- FR-SYNC-03: Proposed test-to-knowledge links are exported for review (file), never written to the DB.

**KNOW - Phase 5, missing knowledge**
- FR-KNOW-01: A per-observation coverage report for every converted sample classifies each test as: covered (approved),
  covered (pending review), exists-but-not-indexed, incorrect retrieval, missing mapping, exists-but-not-approved, missing
  knowledge - stating which classes could not be determined without PostgreSQL.
- FR-KNOW-02: The owner's list of 12 tests without knowledge is re-verified after FR-NORM/FR-RAG and the delta reported.
- FR-KNOW-03: For unresolved gaps, a short doc lists legally reusable candidate sources or a clinician-authored route; no
  scraping, and nothing AI-written is labelled clinician-reviewed.

**PDF - Phase 6, Smart Report generation**
- FR-PDF-01: The generate-from-file body becomes one service function used by both the endpoint and
  `scripts/generate_smart_report.py` (batch/CLI), so samples are converted through the same pipeline.
- FR-PDF-02: Patient-information section shows only FR-EXT-06 fields from the source.
- FR-PDF-03: Report overview shows the panels, total observations, and counts of normal / abnormal / unclassified (BR-SR-04).
- FR-PDF-04: Panel-wise rows show original name, value, unit, original range, status when determinable, explanation when
  supported, clickable citations, and a review-status indication.
- FR-PDF-05: Explanations cover what the test measures, what the result may mean, and limitations, from retrieved knowledge.
- FR-PDF-06: The existing generator and its illustrations/design are reused; no decorative charts or gauges; indicators only
  where the data supports them.
- FR-PDF-07: Outputs per sample: `<storage>/generated_reports/<doc_id>_smart_report_draft.pdf` and
  `<doc_id>_smart_report.json` (structured payload incl. observations, explanations, coverage, warnings).

**QA - Phase 7, testing and validation**
- FR-QA-01: Regression tests run extraction over all 9 synthetic PDFs against `ground_truth.json` (count, names, values,
  units, ranges, page type), committed.
- FR-QA-02: A committed end-to-end test runs the FR-PDF-01 service on a synthetic digital PDF with the LLM and retriever
  stubbed and asserts: PDF produced, banner text present on every page, observation count, unmatched rows preserved,
  no patient identifiers in any LLM prompt.
- FR-QA-03: Invalid-input tests cover image, corrupt PDF, generated Smart Report, zero-observation PDF (synthetic fixtures).
- FR-QA-04: A source-to-output validation report per converted sample (counts, field-level diffs, metadata accuracy, panel
  grouping, specimen-aware matching, citation validity, review-status labels, rendering success).
- FR-QA-05: Real-data acceptance tests (S1 40/40, S2 recorded accuracy) read expected files from the storage dir and fail -
  not skip - when the data is absent.

**WIN - Phase 8, Windows migration preparation**
- FR-WIN-01: Docs: macOS setup, Windows PowerShell setup, DB connection config, Chroma config, PostgreSQL logical
  backup/restore (`pg_dump -Fc` / `pg_restore`) and Chroma backup or reproducible rebuild, test execution, app startup,
  sample report generation.
- FR-WIN-02: Documented source export via `git archive` (tracked files only: no venvs, caches, `.DS_Store`, `._*`, patient
  data, dumps or credentials), with patient reports, dumps and credentials handled separately.
- FR-WIN-03: No document or report claims Windows execution was tested.

**DEL - final delivery**
- FR-DEL-01: A delivery report at `docs/delivery/SMART_REPORT_V1_DELIVERY.md` covering the owner's 11 deliverables (request
  section 14), with real output paths and a pass/fail validation summary per sample, and a changed/new files list.

### Business rules and validations
- BR-SR-01: Every generated PDF shows "DRAFT \u2014 PENDING CLINICIAN REVIEW" (rendered with U+2014) on every page; payload
  `report_status=DRAFT_PENDING_REVIEW`, `release_approved=False`. Nothing in this program can mark a report approved.
- BR-SR-02: Patient information and observations come only from the source PDF. The SQL patient-source pipeline is never called.
- BR-SR-03: Only the source laboratory's printed reference range is shown or used; knowledge-base ranges never substitute.
- BR-SR-04: Normal/abnormal is assigned only when the value is numeric, the source range parses, and units are compatible;
  otherwise UNCLASSIFIED. Qualitative results are never classified by guess.
- BR-SR-05: A chunk is usable only when its status is APPROVED or PENDING_REVIEW and its content use is permitted; all other
  statuses and unknown licensing are excluded.
- BR-SR-06: Pending or unverified knowledge is always labelled as such; nothing is labelled approved or clinician-reviewed
  unless PostgreSQL says APPROVED now.
- BR-SR-07: No explanation without at least one relevant permitted chunk; every explanation cites only supplied chunks.
- BR-SR-08: No patient identifiers (name, patient/lab IDs, DOB, phone, address, referring doctor) in any LLM prompt or
  external request.
- BR-SR-09: No writes to the PostgreSQL knowledge DB or ChromaDB without owner authorization (chroma-integrity gate).
- BR-SR-10: No diagnosis from lab values alone and no treatment recommendations.
- BR-SR-11: Values are never coerced from qualitative to numeric.
- BR-SR-12: A LOINC code is never assigned against specimen or unit evidence; assigned codes are candidates (PENDING_REVIEW).
- BR-SR-13: A rejected input produces no report file.
- BR-SR-14: No logic keyed to a specific document id, patient, or laboratory layout.
- BR-SR-15: No stage failure is silent: it reaches `processing_warnings` and the log.

### Scope
**In:** everything above, on the active generate-from-file workflow.
**Out:** SQL-based patient source pipeline (isolate only: may be left mounted but never called by the active workflow;
no deletion), authentication, deployment, admin/UI features, CORS hardening, any write to PostgreSQL or ChromaDB, new
crawling or scraping, new embedding model, OCR rewrite, re-chunking, knowledge approval actions, Windows execution
(owner step), deleting stray files or zips (owner decision).

### UX notes
PDF states per observation: explained (approved knowledge), explained (pending-review knowledge, labelled), explanation
unavailable (clinician review required), unmatched test (shown, no explanation). Report-level warnings section lists
processing warnings and knowledge-coverage gaps in plain language.

## Part 2 - Build readiness

- **Owned directories:** set by the architect's ownership map (company/specs/ownership-smart-report-v1.md), one lane per
  directory set, disjoint. Shared contract files are owned by the waist (architect) and frozen after Wave 0.
- **Invariants in play:** CLAUDE.md "Medical safety invariants", "Database safety", "Patient data"; BR-SR-01..15.
- **Frozen surfaces touched:** `app/services/smart_report/knowledge/vector_store.py` (FR-ENV-03) - granted by brief to the
  retrieval lane only; `requirements.txt` only if a lane must add a package (CR). `sql/**`, `test_documents/**`,
  `company/chroma-baseline.sha256` are NOT touched.
- **Data model impact:** none in PostgreSQL or Chroma. JSON artifact shapes under `storage/processed/<doc>/` change additively
  (new keys; existing keys kept) per the waist contract.
- **Contracts impact:** additive observation/report payload contract landed by the waist; new closed vocabularies
  (value type, match status, explanation status, knowledge review status as displayed) as `str` Enums.
- **Environment facts:** see RESUME spawn facts. PostgreSQL is unreachable on this Mac; Groq is reachable (key in `.env`).
- **Open questions and chosen fallbacks:**
  - OQ-SR-01: PostgreSQL unreachable on macOS. FALLBACK: resolve status from Chroma metadata (legacy + export keys), mark
    `UNVERIFIED_AGAINST_POSTGRES`; APPROVED-at-export is displayed as "approved at export, not re-verified"; PG resolver is
    implemented and unit-tested with a fake; real PG checks run when the owner provides a dump. Owner decision pending.
  - OQ-SR-02: Link tables are empty. FALLBACK: a curated in-repo test-concept -> knowledge document mapping (by MedlinePlus
    canonical URL / document id) used only as a relevance signal and labelled curated; proposed DB link rows exported per
    FR-SYNC-03.
  - OQ-SR-03: Pending-review knowledge in drafts. FALLBACK: permitted for draft explanations with an explicit
    "based on knowledge pending clinician review" label (existing banner policy in `pdf_generator.py`).
  - OQ-SR-04: Real-data acceptance fixtures. FALLBACK: hand-verified expected files live under
    `<storage>/validation/expected/` (gitignored real data); tests read them through the paths module and fail when absent.
  - OQ-SR-05: Image uploads. FALLBACK: generate-from-file rejects non-PDF with 415 and a reason; other legacy endpoints untouched.
  - OQ-SR-06: LLM unavailable (no key, network, error). FALLBACK: explanation status EXPLANATION_UNAVAILABLE with a warning;
    the report is still generated.
  - OQ-SR-07: Detecting a previously generated Smart Report. FALLBACK: the generator stamps PDF metadata (producer/subject
    marker) on every output; detection checks that marker OR the banner text / report title on page 1.
- **Verification plan:** FR-QA-01..05 tests (committed and real-data), gates (models, compile, chroma-integrity, tests),
  CEO eyes on rendered pages of every generated sample, auditor per merge, chroma-integrity after the full sample run.

## Spec-ready checklist
- [x] Every FR has a stable ID and an acceptance criterion (inline or via FR-QA)
- [x] Out-of-scope is explicit
- [x] Every open question has a single decided fallback
- [x] Owned directories named (ownership map, architect) and disjoint
- [x] Frozen-surface needs identified (vector_store.py grant; no CR needed otherwise)
- [x] Data/contract impact stated
- [x] Verification plan covers every FR
